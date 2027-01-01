"""
digital_skills/service/cv_ocr_service.py
========================================
Extracts clean, reading-order-preserved text from uploaded CVs across PDF, DOCX,
and image formats.

Extraction strategy
-------------------
  - DOCX (.docx)      : python-docx (paragraphs + tables)
  - PDF  (.pdf)       : PyMuPDF layout-sorted native text extraction; if a page
                        has sparse text (< 40 non-whitespace chars, e.g. scanned
                        or image-only PDF), renders the page to PNG at 260 DPI
                        and runs OCR.
  - Image (.png/.jpg) : EXIF orientation fix, upscaling, contrast/sharpening
                        preprocessing, confidence-filtered RapidOCR with
                        two-column reading order detection, plus optional
                        Tesseract / Gemini Vision fallback for noisy scans.
"""

import base64
import io
import logging
import os
import re
import threading
from typing import List, Optional, Tuple

import numpy as np
from django.conf import settings

logger = logging.getLogger(__name__)

MAX_PDF_OCR_PAGES = 6
MIN_NATIVE_CHARS_PER_PAGE = 40
MIN_OCR_BOX_CONFIDENCE = 0.58
PDF_RENDER_DPI = 260
SUPPORTED_EXTENSIONS = {'.pdf', '.docx', '.png', '.jpg', '.jpeg', '.webp'}

_rapidocr_lock = threading.Lock()
_rapidocr_instance = None
_rapidocr_failed = False

_LIGATURE_MAP = str.maketrans({
    '\ufb00': 'ff',
    '\ufb01': 'fi',
    '\ufb02': 'fl',
    '\ufb03': 'ffi',
    '\ufb04': 'ffl',
    '\ufb05': 'ft',
    '\ufb06': 'st',
    '\u00a0': ' ',
    '\u2018': "'",
    '\u2019': "'",
    '\u201c': '"',
    '\u201d': '"',
    '\u2013': '-',
    '\u2014': '-',
    '\u200b': '',
    '\ufeff': '',
})


def clean_extracted_cv_text(raw_text: str) -> str:
    """
    Normalise ligatures, smart punctuation, hyphenated wraps, and strip
    spurious OCR border/symbol artifacts while keeping genuine CV lines.
    """
    if not raw_text:
        return ''

    text = raw_text.translate(_LIGATURE_MAP)
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    # Rejoin soft hyphenated word wraps across lines: "develop-\nment" -> "development"
    text = re.sub(r'([A-Za-z]{2,})-\s*\n\s*([a-z]{2,})', r'\1\2', text)

    cleaned_lines: List[str] = []
    for line in text.splitlines():
        line = re.sub(r'^[\u2022\u25aa\u25cf\u25e6\u2023\u2219]+\s*', '- ', line.strip())
        line = re.sub(r'[ \t]{2,}', ' ', line).strip()
        if not line:
            if cleaned_lines and cleaned_lines[-1] != '':
                cleaned_lines.append('')
            continue

        # Drop pure symbol / border / OCR-speckle lines
        alnum_chars = sum(1 for c in line if c.isalnum())
        if alnum_chars == 0:
            continue
        if len(line) <= 2 and line.upper() not in {'R', 'C', 'C#', 'AI', 'UI', 'UX', 'GO', 'IT', 'HR', 'CV', 'NG'}:
            # Isolated single-letter artifacts like "l", "|", "o" from borders/avatars
            if not line.isdigit():
                continue
        if len(line) >= 5 and (alnum_chars / len(line)) < 0.35:
            # Mostly weird punctuation/OCR garbage like "| ~ _ / * %"
            continue

        cleaned_lines.append(line)

    while cleaned_lines and cleaned_lines[-1] == '':
        cleaned_lines.pop()

    combined = '\n'.join(cleaned_lines)
    combined = re.sub(r'\n{3,}', '\n\n', combined)
    return combined.strip()


def _text_quality_score(text: str, avg_conf: float = 0.85) -> float:
    """
    Estimate readability & structural quality in [0.0, 1.0+] so multi-variant OCR
    passes pick the cleanest result rather than the longest noisy string.
    """
    clean = (text or '').strip()
    if not clean:
        return 0.0
    words = [w for w in clean.split() if any(c.isalnum() for c in w)]
    if len(words) < 3:
        return 0.05 * avg_conf

    # Words with recognizable characters (mostly letters/digits, not gibberish punctuation)
    clean_words = sum(
        1 for w in words
        if sum(1 for c in w if c.isalnum() or c in "-'./+#@:&,()") / len(w) >= 0.8
    )
    word_ratio = clean_words / len(words)
    length_factor = min(1.0, len(words) / 80.0)
    return round(avg_conf * 0.55 + word_ratio * 0.35 + length_factor * 0.10, 4)


def _get_rapidocr():
    """Lazily initialise and cache the RapidOCR engine once per process."""
    global _rapidocr_instance, _rapidocr_failed
    if _rapidocr_instance is not None:
        return _rapidocr_instance
    if _rapidocr_failed:
        return None
    with _rapidocr_lock:
        if _rapidocr_instance is not None:
            return _rapidocr_instance
        if _rapidocr_failed:
            return None
        try:
            from rapidocr_onnxruntime import RapidOCR
            _rapidocr_instance = RapidOCR()
            return _rapidocr_instance
        except Exception as exc:
            logger.info('RapidOCR unavailable (%s); will try fallback OCR.', exc)
            _rapidocr_failed = True
            return None


def _prepare_ocr_variants(image_bytes: bytes) -> List[Tuple[str, np.ndarray, int]]:
    """
    Fix EXIF rotation, upscale low-res scans/photos, and produce preprocessed RGB
    variants for cleaner OCR accuracy.
    """
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps

    img = Image.open(io.BytesIO(image_bytes))
    img = ImageOps.exif_transpose(img).convert('RGB')

    w, h = img.size
    min_side = min(w, h)
    max_side = max(w, h)
    # Upscale small/compressed phone photos or screenshots so small fonts read clearly
    if 0 < min_side < 1400 and max_side < 2400:
        scale = min(2.2, 1600.0 / float(max_side))
        if scale > 1.1:
            resampling = getattr(Image, 'Resampling', Image).LANCZOS
            img = img.resize((int(w * scale), int(h * scale)), resampling)
            w, h = img.size

    # Variant 1: Auto-contrasted & gently sharpened RGB
    v1 = ImageOps.autocontrast(img, cutoff=1)
    v1 = v1.filter(ImageFilter.UnsharpMask(radius=1.1, percent=115, threshold=3))

    # Variant 2: High-contrast grayscale -> RGB (helps faded scans & coloured sidebars)
    gray = ImageOps.grayscale(img)
    gray = ImageOps.autocontrast(gray, cutoff=2)
    gray = ImageEnhance.Contrast(gray).enhance(1.35)
    v2 = gray.convert('RGB')

    return [
        ('rgb_sharp', np.array(v1), w),
        ('gray_contrast', np.array(v2), w),
    ]


def _sort_ocr_boxes_reading_order(result: list, img_width: int) -> Tuple[List[str], float]:
    """
    Filter low-confidence detections and order text boxes naturally,
    separating two-column CV sidebars when clearly present.
    """
    valid = []
    for item in result or []:
        if not item or len(item) < 2 or not item[0]:
            continue
        txt = str(item[1]).strip()
        if not txt:
            continue
        conf = float(item[2]) if len(item) >= 3 and item[2] is not None else 0.85
        if conf < MIN_OCR_BOX_CONFIDENCE:
            continue
        xs = [pt[0] for pt in item[0]]
        ys = [pt[1] for pt in item[0]]
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        y_mid = (y0 + y1) / 2.0
        cx = (x0 + x1) / 2.0
        h = max(8.0, y1 - y0)
        valid.append((x0, x1, y_mid, cx, h, txt, conf))

    if not valid:
        return [], 0.0

    avg_conf = sum(v[6] for v in valid) / len(valid)
    heights = sorted(v[4] for v in valid)
    median_h = heights[len(heights) // 2]
    row_bucket = max(10.0, median_h * 0.65)

    # Detect two-column layout: split gutter around 42%-46% of image width
    left_items = [v for v in valid if v[1] <= img_width * 0.45]
    right_items = [v for v in valid if v[0] >= img_width * 0.42]
    gutter_cross = [v for v in valid if v[0] < img_width * 0.40 and v[1] > img_width * 0.52]

    if len(left_items) >= 4 and len(right_items) >= 4 and len(gutter_cross) <= max(2, int(0.18 * len(valid))):
        # Separate top full-width header lines above the two-column region
        col_top = min(min(v[2] for v in left_items), min(v[2] for v in right_items))
        header = [v for v in gutter_cross if v[2] <= col_top + median_h * 3]
        body_left = [v for v in valid if v not in header and v[3] < img_width * 0.44]
        body_right = [v for v in valid if v not in header and v not in body_left]

        def row_sort(seq):
            return sorted(seq, key=lambda v: (round(v[2] / row_bucket) * row_bucket, v[0]))

        ordered = row_sort(header) + row_sort(body_left) + row_sort(body_right)
    else:
        ordered = sorted(valid, key=lambda v: (round(v[2] / row_bucket) * row_bucket, v[0]))

    # Merge fragments on nearly the same baseline unless far apart horizontally
    lines: List[str] = []
    cur_y: Optional[float] = None
    cur_parts: List[str] = []
    for x0, x1, y_mid, _cx, _h, txt, _conf in ordered:
        if cur_y is None or abs(y_mid - cur_y) <= row_bucket * 0.55:
            cur_parts.append(txt)
            cur_y = y_mid if cur_y is None else (cur_y + y_mid) / 2.0
        else:
            lines.append(' '.join(cur_parts))
            cur_parts = [txt]
            cur_y = y_mid
    if cur_parts:
        lines.append(' '.join(cur_parts))

    return lines, avg_conf


def _ocr_with_rapidocr(image_bytes: bytes) -> Tuple[str, float]:
    """Run RapidOCR on preprocessed variants and return (cleaned_text, quality_score)."""
    engine = _get_rapidocr()
    if engine is None:
        return '', 0.0
    try:
        variants = _prepare_ocr_variants(image_bytes)
    except Exception as exc:
        logger.warning('Image preprocessing failed: %s', exc)
        return '', 0.0

    best_text = ''
    best_quality = 0.0

    for _name, arr, width in variants:
        try:
            result, _ = engine(arr)
            if not result:
                continue
            lines, avg_conf = _sort_ocr_boxes_reading_order(result, width)
            candidate = clean_extracted_cv_text('\n'.join(lines))
            qual = _text_quality_score(candidate, avg_conf=avg_conf)
            if qual > best_quality:
                best_text = candidate
                best_quality = qual
            # Early stop when the first variant already achieved very clean high confidence
            if best_quality >= 0.86 and len(best_text) >= 120:
                break
        except Exception as exc:
            logger.warning('RapidOCR pass failed (%s): %s', _name, exc)

    return best_text, best_quality


def _ocr_with_tesseract(image_bytes: bytes) -> str:
    """Optional pytesseract fallback if installed with a local tesseract binary."""
    try:
        import pytesseract
        from PIL import Image, ImageOps

        img = ImageOps.exif_transpose(Image.open(io.BytesIO(image_bytes))).convert('L')
        img = ImageOps.autocontrast(img, cutoff=2)
        raw = pytesseract.image_to_string(img, config='--oem 3 --psm 6') or ''
        return clean_extracted_cv_text(raw)
    except Exception:
        return ''


def _ocr_with_gemini_vision(image_bytes: bytes, mime_type: str = 'image/png') -> str:
    """Fallback OCR via Gemini Vision REST API when GEMINI_API_KEY is configured."""
    api_key = (
        os.environ.get('GEMINI_API_KEY')
        or getattr(settings, 'GEMINI_API_KEY', '')
        or ''
    ).strip()
    if not api_key:
        return ''

    model = os.environ.get('GEMINI_CV_MODEL', 'gemini-2.5-flash').strip() or 'gemini-2.5-flash'
    url = f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}'
    payload = {
        'contents': [{
            'parts': [
                {
                    'text': (
                        'Transcribe all readable text from this CV/resume image accurately. '
                        'Read column-by-column so two-column layouts do not mix lines together, '
                        'preserve section headings and bullet points, and do not invent any text. '
                        'Return only the plain transcribed text.'
                    ),
                },
                {'inlineData': {'mimeType': mime_type, 'data': base64.b64encode(image_bytes).decode('ascii')}},
            ]
        }]
    }
    try:
        import requests
        resp = requests.post(url, json=payload, timeout=(8, 45))
        if resp.status_code != 200:
            logger.warning('Gemini Vision OCR returned %s: %s', resp.status_code, resp.text[:200])
            return ''
        data = resp.json()
        candidates = data.get('candidates') or []
        if not candidates:
            return ''
        parts = candidates[0].get('content', {}).get('parts', [])
        raw = '\n'.join(p.get('text', '') for p in parts if p.get('text')).strip()
        return clean_extracted_cv_text(raw)
    except Exception as exc:
        logger.warning('Gemini Vision OCR failed: %s', exc)
        return ''


def ocr_image_bytes(image_bytes: bytes, mime_type: str = 'image/png') -> Tuple[str, str]:
    """
    Run OCR on image bytes using available engines in priority order, upgrading to
    fallback engines when RapidOCR is noisy or low-confidence.
    Returns (cleaned_text, method_name).
    """
    candidates: List[Tuple[str, str, float]] = []

    text_rapid, qual_rapid = _ocr_with_rapidocr(image_bytes)
    if text_rapid:
        candidates.append((text_rapid, 'ocr_rapidocr', qual_rapid))

    # Return straight away only when RapidOCR clearly produced rich, crisp text
    if qual_rapid >= 0.78 and len(text_rapid.strip()) >= 80:
        return text_rapid.strip(), 'ocr_rapidocr'

    text_tess = _ocr_with_tesseract(image_bytes)
    if len(text_tess.strip()) >= 15:
        candidates.append((text_tess, 'ocr_tesseract', _text_quality_score(text_tess, avg_conf=0.80)))

    # If local OCR failed or quality is weak, try Gemini Vision if GEMINI_API_KEY is present
    best_local_qual = max((c[2] for c in candidates), default=0.0)
    if best_local_qual < 0.72 or len(text_rapid.strip()) < 40:
        text_gemini = _ocr_with_gemini_vision(image_bytes, mime_type=mime_type)
        if text_gemini.strip():
            candidates.append((text_gemini, 'gemini_vision', _text_quality_score(text_gemini, avg_conf=0.92)))

    if candidates:
        best_text, best_method, _ = max(candidates, key=lambda item: (item[2], len(item[0])))
        if len(best_text.strip()) >= 15:
            return best_text.strip(), best_method

    return (text_rapid or text_tess or '').strip(), 'ocr_empty'


def _extract_docx_bytes(file_bytes: bytes) -> Tuple[str, str]:
    """Extract paragraph and table text from a .docx file."""
    from docx import Document

    doc = Document(io.BytesIO(file_bytes))
    chunks = []
    for para in doc.paragraphs:
        t = para.text.strip()
        if t:
            chunks.append(t)

    for table in doc.tables:
        for row in table.rows:
            row_cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if row_cells:
                chunks.append(' | '.join(dict.fromkeys(row_cells)))

    return clean_extracted_cv_text('\n'.join(chunks)), 'docx'


def _extract_pdf_bytes(file_bytes: bytes) -> Tuple[str, str]:
    """
    Extract text from PDF via PyMuPDF with layout sorting; runs high-DPI OCR on
    any page lacking embedded text (e.g. scanned CVs or exported image PDFs).
    """
    import fitz  # PyMuPDF

    doc = fitz.open(stream=file_bytes, filetype='pdf')
    page_texts = []
    used_ocr = False
    ocr_method = 'ocr_rapidocr'

    try:
        for idx, page in enumerate(doc):
            try:
                native_raw = page.get_text('text', sort=True) or ''
            except TypeError:
                native_raw = page.get_text('text') or ''
            native = clean_extracted_cv_text(native_raw)
            non_ws_len = len(''.join(native.split()))
            if non_ws_len >= MIN_NATIVE_CHARS_PER_PAGE:
                page_texts.append(native)
            elif idx < MAX_PDF_OCR_PAGES:
                pix = page.get_pixmap(dpi=PDF_RENDER_DPI)
                png_bytes = pix.tobytes('png')
                ocr_txt, method = ocr_image_bytes(png_bytes, mime_type='image/png')
                if ocr_txt:
                    used_ocr = True
                    ocr_method = method
                    page_texts.append(ocr_txt)
                elif native:
                    page_texts.append(native)
            elif native:
                page_texts.append(native)
    finally:
        doc.close()

    combined = '\n\n'.join(t for t in page_texts if t).strip()
    if used_ocr:
        return combined, f'pdf_{ocr_method}'
    return combined, 'pdf_text'


def extract_text_from_cv_bytes(file_bytes: bytes, filename: str) -> Tuple[str, str]:
    """
    Extract plain text from a CV file buffer.

    Args:
        file_bytes: Raw bytes of the uploaded CV.
        filename:   Original filename (used to determine extension).

    Returns:
        (extracted_text, extraction_method)
    """
    ext = os.path.splitext((filename or '').lower())[1]
    if ext == '.docx':
        return _extract_docx_bytes(file_bytes)
    if ext == '.pdf':
        return _extract_pdf_bytes(file_bytes)
    if ext in {'.png', '.jpg', '.jpeg', '.webp'}:
        mime_map = {
            '.png': 'image/png',
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
            '.webp': 'image/webp',
        }
        return ocr_image_bytes(file_bytes, mime_type=mime_map.get(ext, 'image/png'))

    raise ValueError(f'Unsupported CV file format: {ext or "unknown"}')


def _parse_cloudinary_url(url: str) -> Optional[Tuple[str, str, str]]:
    """
    Extract (resource_type, delivery_type, public_id) from a res.cloudinary.com URL.
    Returns None if the URL is not a recognized Cloudinary delivery URL.
    """
    from urllib.parse import unquote, urlsplit

    parts = urlsplit(url)
    if parts.netloc.lower() != 'res.cloudinary.com':
        return None

    m = re.match(
        r'^/[^/]+/(?P<resource_type>image|raw|video)/(?P<delivery_type>upload|private|authenticated)/(?:v\d+/)?(?P<public_id>.+)$',
        parts.path,
    )
    if not m:
        return None

    return (
        m.group('resource_type'),
        m.group('delivery_type'),
        unquote(m.group('public_id')),
    )


def _fetch_cloudinary_private_url(url: str) -> Optional[bytes]:
    """
    Download a Cloudinary asset via the signed API download endpoint so files
    remain readable even when public PDF/raw delivery returns 401 Unauthorized.
    """
    parsed = _parse_cloudinary_url(url)
    if not parsed:
        return None

    resource_type, delivery_type, public_id = parsed
    cl_cfg = getattr(settings, 'CLOUDINARY_STORAGE', {}) or {}
    cloud_name = cl_cfg.get('CLOUD_NAME') or os.environ.get('CLOUDINARY_CLOUD_NAME', '')
    api_key = cl_cfg.get('API_KEY') or os.environ.get('CLOUDINARY_API_KEY', '')
    api_secret = cl_cfg.get('API_SECRET') or os.environ.get('CLOUDINARY_API_SECRET', '')

    if not all([cloud_name, api_key, api_secret]):
        return None

    try:
        import time
        import requests
        from cloudinary.utils import private_download_url

        if resource_type == 'raw':
            pid, fmt = public_id, ''
        else:
            pid, ext = os.path.splitext(public_id)
            fmt = ext.lstrip('.')

        signed_url = private_download_url(
            pid,
            fmt,
            resource_type=resource_type,
            type=delivery_type,
            expires_at=int(time.time()) + 300,
            cloud_name=cloud_name,
            api_key=api_key,
            api_secret=api_secret,
        )
        resp = requests.get(signed_url, timeout=(8, 30))
        resp.raise_for_status()
        if resp.content:
            return resp.content
    except Exception as exc:
        logger.warning('Signed Cloudinary download failed for %s: %s', url, exc)

    return None


def read_cv_file_bytes(cv_upload) -> Tuple[bytes, str]:
    """
    Read raw bytes from a CVUpload instance regardless of storage backend
    (local FileSystemStorage or remote Cloudinary storage).
    """
    filename = cv_upload.original_filename or os.path.basename(cv_upload.cv_file.name or 'cv.pdf')
    try:
        with cv_upload.cv_file.open('rb') as fh:
            data = fh.read()
        if data:
            return data, filename
    except Exception as exc:
        logger.info('Direct storage open failed (%s); trying URL fetch.', exc)

    url = getattr(cv_upload.cv_file, 'url', None)
    if url and url.startswith(('http://', 'https://')):
        import requests

        try:
            resp = requests.get(url, timeout=(8, 30))
            resp.raise_for_status()
            return resp.content, filename
        except requests.HTTPError as exc:
            status_code = exc.response.status_code if exc.response is not None else None
            if status_code in (401, 403):
                logger.info(
                    'Public fetch returned HTTP %s for %s; trying signed Cloudinary download.',
                    status_code, url,
                )
                signed_bytes = _fetch_cloudinary_private_url(url)
                if signed_bytes:
                    return signed_bytes, filename
            raise

    raise FileNotFoundError(f'Could not read CV file for CVUpload {cv_upload.pk}')
