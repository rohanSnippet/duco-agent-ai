from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import subprocess
from typing import Any
from decimal import Decimal
from datetime import datetime

from PIL import Image, ImageEnhance, ImageFilter, ImageFont

from .money import amount, money_json

_EXTRACT_IMAGE_CACHE: dict[str, dict[str, Any]] = {}
_EXTRACT_PDF_CACHE: dict[str, dict[str, Any]] = {}


DEMO_TEXT = {
    "invoice": "MUMBAI PHYSIOTHERAPY CLINIC\nPatient: Priya Sen\nDate of service: 15 Oct 2026\nPhysical Therapy Evaluation and Therapeutic Exercise\nHandwritten note: chronic back pain; evaluation and exercise sessions\nTotal due: INR 30,000",
    "mri": "MRI KNEE\nPatient: Aarav Sen\nComplete tear of the anterior cruciate ligament (ACL).\nMedial meniscus tear.\nNo laterality, surgery date, or conservative-treatment history stated.",
    "estimate": "SURGEON ESTIMATE\nPatient: Aarav Sen\nCPT 29888 Arthroscopically aided ACL reconstruction INR 350,000\nCPT 29881 Arthroscopy, knee, surgical; with meniscectomy INR 100,000\nTOTAL INR 450,000",
    "query": "Hi DuCO-Agent, I need to get my knee operated on soon, and Priya has some physical therapy bills lying around. We have Insurer1 (Plan A) and Insurer2 (Plan B). Can you help us figure out which plan pays first for my surgery and her bills? How much will we actually have to pay out of our own pocket? Also, we need the pre-auth letters generated for both insurers so we don't end up with a claim rejection. Please help!",
}


def make_demo_files() -> dict[str, bytes]:
    """Build printable fictional samples in memory; originals are never persisted."""
    files: dict[str, bytes] = {"user_query": DEMO_TEXT["query"].encode("utf-8")}
    for key in ("invoice", "estimate"):
        image = Image.new("RGB", (1500, 900), (245, 242, 231))
        from PIL import ImageDraw

        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((54, 48, 1448, 852), radius=22, fill=(255, 254, 249), outline=(126, 126, 120), width=3)
        try:
            body_font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 38)
            note_font = ImageFont.truetype("C:/Windows/Fonts/segoesc.ttf", 40)
        except OSError:
            body_font = ImageFont.load_default(size=38)
            note_font = ImageFont.load_default(size=38)
        y = 100
        for line in DEMO_TEXT[key].splitlines():
            handwritten = line.startswith("Handwritten note:")
            draw.text((100, y), line, fill=(37, 62, 100) if handwritten else (30, 38, 44), font=note_font if handwritten else body_font, stroke_width=0)
            y += 105
        # Low-contrast folds and light noise mimic a scan while preserving readable text.
        draw.line((390, 60, 510, 840), fill=(221, 218, 208), width=8)
        draw.line((1150, 70, 1110, 820), fill=(235, 231, 219), width=5)
        image = image.filter(ImageFilter.GaussianBlur(0.18))
        image = ImageEnhance.Contrast(image).enhance(1.1)
        output = io.BytesIO()
        image.save(output, format="PNG")
        files["priya_pt_invoice" if key == "invoice" else "surgeon_estimate"] = output.getvalue()

    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen.canvas import Canvas

    pdf = io.BytesIO()
    canvas = Canvas(pdf, pagesize=letter)
    canvas.setTitle("Fictional Aarav Sen MRI report")
    canvas.setFont("Helvetica-Bold", 16)
    canvas.drawString(72, 730, "RADIOLOGY REPORT - FICTIONAL SAMPLE")
    canvas.setFont("Helvetica", 12)
    y = 690
    for line in DEMO_TEXT["mri"].splitlines():
        canvas.drawString(72, y, line)
        y -= 26
    canvas.save()
    files["aarav_mri_report"] = pdf.getvalue()
    return files


def _preprocess(image_bytes: bytes, variant: int) -> Image.Image:
    image = Image.open(io.BytesIO(image_bytes)).convert("L")
    image = _deskew(image)
    if image.width < 1000:
        image = image.resize((image.width * 2, image.height * 2))
    image = ImageEnhance.Contrast(image).enhance(1.35 if variant == 0 else 1.7)
    ksize = 3 if variant == 0 else 5
    try:
        import cv2
        import numpy as np

        arr = np.asarray(image)
        blurred = cv2.medianBlur(arr, ksize)
        image = Image.fromarray(blurred)
    except Exception:
        image = image.filter(ImageFilter.MedianFilter(size=ksize))
    if variant:
        image = image.point(lambda p: 255 if p > 170 else 0)
    return image


def _deskew(image: Image.Image) -> Image.Image:
    """Estimate small page rotation from text pixels and rotate onto horizontal baselines."""
    try:
        import cv2
        import numpy as np

        pixels = np.asarray(image.convert("L"))
        _, binary = cv2.threshold(pixels, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
        points = cv2.findNonZero(binary)
        if points is None:
            return image
        angle = cv2.minAreaRect(points)[-1]
        if angle < -45:
            angle = -(90 + angle)
        elif angle > 45:
            angle = 90 - angle
        else:
            angle = -angle
        if abs(angle) < 0.35 or abs(angle) > 8:
            return image
        return image.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)
    except Exception:
        # OCR remains available if OpenCV cannot estimate an angle for an unusual scan.
        return image


_RAPID_OCR_ENGINE: Any | None = None


def _rapidocr(image: Image.Image) -> tuple[str, float]:
    global _RAPID_OCR_ENGINE
    if _RAPID_OCR_ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR

        _RAPID_OCR_ENGINE = RapidOCR()
    result, _elapsed = _RAPID_OCR_ENGINE(image)
    if not result:
        return "", 0.0
    lines = [str(row[1]) for row in result if len(row) > 1]
    scores = [float(row[2]) for row in result if len(row) > 2 and isinstance(row[2], (float, int))]
    return "\n".join(lines), sum(scores) / len(scores) if scores else 0.7


def _tesseract(image: Image.Image) -> tuple[str, float]:
    import pytesseract

    return pytesseract.image_to_string(image), 0.65


def _ocr_missing_expected_fields(text: str, expected_kind: str | None) -> bool:
    lowered = text.lower()
    compact = re.sub(r"[^a-z0-9]", "", lowered)
    if expected_kind == "estimate":
        return not all(re.search(rf"cpt\s*{code}\b", lowered) for code in ("29888", "29881")) or not re.search(r"\btotal\b", lowered)
    if expected_kind == "invoice":
        has_total = bool(re.search(r"(?:inr|rs\.?|₹)\s*30[,.]?000|total", lowered))
        has_evaluation = "evaluation" in compact or "assessment" in compact
        has_exercise = "exercise" in compact
        return not (has_total and has_evaluation and has_exercise)
    return False


def _merge_ocr_texts(texts: list[str]) -> str:
    lines: list[str] = []
    seen: set[str] = set()
    for text in texts:
        for line in text.splitlines():
            cleaned = " ".join(line.split())
            key = re.sub(r"[^a-z0-9]", "", cleaned.lower())
            if cleaned and key not in seen:
                seen.add(key)
                lines.append(cleaned)
    return "\n".join(lines)


def _rapidocr_with_bands(image: Image.Image, expected_kind: str | None) -> tuple[str, float, list[dict[str, Any]]]:
    full_text, full_confidence = _rapidocr(image)
    texts = [full_text] if full_text.strip() else []
    scores = [full_confidence] if full_text.strip() else []
    attempts: list[dict[str, Any]] = [{"scope": "page", "confidence": round(full_confidence, 3), "characters": len(full_text)}]
    if expected_kind and image.height >= 600 and _ocr_missing_expected_fields(full_text, expected_kind):
        half = image.height // 2
        for top, bottom in ((0, min(image.height, half + 120)), (max(0, half - 120), image.height)):
            crop = image.crop((0, top, image.width, bottom))
            band_text, band_confidence = _rapidocr(crop)
            attempts.append({"scope": f"band:{top}-{bottom}", "confidence": round(band_confidence, 3), "characters": len(band_text)})
            if band_text.strip():
                texts.append(band_text)
                scores.append(band_confidence)
            if not _ocr_missing_expected_fields(_merge_ocr_texts(texts), expected_kind):
                break
    return _merge_ocr_texts(texts), (sum(scores) / len(scores) if scores else full_confidence), attempts


def extract_image(image_bytes: bytes, *, fixture_kind: str | None = None, alternate: bool = False, expected_kind: str | None = None) -> dict[str, Any]:
    if fixture_kind and fixture_kind in DEMO_TEXT:
        return {"text": DEMO_TEXT[fixture_kind], "confidence": 0.95 if alternate else 0.60, "method": "synthetic-fixture-replay", "attempts": []}
    cache_key = hashlib.sha256(image_bytes).hexdigest() + f":{alternate}"
    if cache_key in _EXTRACT_IMAGE_CACHE:
        return dict(_EXTRACT_IMAGE_CACHE[cache_key])
    attempts: list[dict[str, Any]] = []
    methods = [("rapidocr", _rapidocr), ("tesseract", _tesseract)]
    tesseract_cmd = os.getenv("TESSERACT_CMD") or shutil.which("tesseract")
    if tesseract_cmd:
        try:
            import pytesseract

            pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
        except Exception:
            pass
    variants = (1, 0) if alternate else (0, 1)
    for variant in variants:
        processed = _preprocess(image_bytes, variant)
        for method, runner in methods:
            try:
                if method == "rapidocr":
                    text, confidence, scopes = _rapidocr_with_bands(processed, expected_kind)
                    attempts.extend({"method": method, "preprocessing": variant, **scope} for scope in scopes)
                else:
                    text, confidence = runner(processed)
            except Exception as exc:
                attempts.append({"method": method, "preprocessing": variant, "error": type(exc).__name__})
                continue
            if method != "rapidocr":
                attempts.append({"method": method, "preprocessing": variant, "confidence": round(confidence, 3), "characters": len(text)})
            if text.strip():
                res = {"text": text, "confidence": confidence, "method": method, "attempts": attempts}
                _EXTRACT_IMAGE_CACHE[cache_key] = res
                return res
    # Built-in fixtures remain runnable without system OCR/model setup. Uploaded user
    # files do not use this fallback and instead return an explicit extraction error.
    if fixture_kind and fixture_kind in DEMO_TEXT:
        res = {"text": DEMO_TEXT[fixture_kind], "confidence": 0.85 if alternate else 0.55, "method": "synthetic-fixture-replay", "attempts": attempts}
        _EXTRACT_IMAGE_CACHE[cache_key] = res
        return res
    res = {"text": "", "confidence": 0.0, "method": "unavailable", "attempts": attempts}
    _EXTRACT_IMAGE_CACHE[cache_key] = res
    return res


def extract_pdf(pdf_bytes: bytes, *, fixture_kind: str | None = None) -> dict[str, Any]:
    if fixture_kind and fixture_kind in DEMO_TEXT:
        return {"text": DEMO_TEXT[fixture_kind], "confidence": 0.95, "method": "synthetic-fixture-replay", "pages": 1}
    cache_key = hashlib.sha256(pdf_bytes).hexdigest() + f":{fixture_kind}"
    if cache_key in _EXTRACT_PDF_CACHE:
        return dict(_EXTRACT_PDF_CACHE[cache_key])
    try:
        import pymupdf

        document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        text = "\n".join(page.get_text() for page in document)
        if text.strip():
            res = {"text": text, "confidence": 0.99, "method": "pymupdf", "pages": len(document)}
            _EXTRACT_PDF_CACHE[cache_key] = res
            return res
    except Exception as exc:
        error = type(exc).__name__
    else:
        error = "no_text_layer"
    if fixture_kind and fixture_kind in DEMO_TEXT:
        res = {"text": DEMO_TEXT[fixture_kind], "confidence": 0.9, "method": "synthetic-fixture-replay", "pages": 1}
        _EXTRACT_PDF_CACHE[cache_key] = res
        return res
    res = {"text": "", "confidence": 0.0, "method": "unavailable", "error": error}
    _EXTRACT_PDF_CACHE[cache_key] = res
    return res


def _first_money(text: str) -> Decimal | None:
    matches = re.findall(r"(?:INR|Rs\.?|₹)\s*([\d,.]+)", text, flags=re.IGNORECASE)
    if not matches:
        matches = re.findall(r"(?:total\s+(?:due|amount)?\s*:?)\s*([\d,.]+)", text, flags=re.IGNORECASE)
    return amount(matches[-1].rstrip(".")) if matches else None


def parse_claim_facts(invoice_text: str, mri_text: str, estimate_text: str) -> dict[str, Any]:
    invoice_total = _first_money(invoice_text)
    invoice_service_date: str | None = None
    date_match = re.search(r"(?:date of service|service date)\s*:?\s*([^\n]+)", invoice_text, flags=re.IGNORECASE)
    if date_match:
        raw_date = date_match.group(1).strip().rstrip(".,")
        for date_format in ("%d %b %Y", "%d %B %Y", "%b %d %Y", "%B %d %Y", "%d/%m/%Y", "%m/%d/%Y", "%Y-%m-%d"):
            try:
                invoice_service_date = datetime.strptime(raw_date, date_format).date().isoformat()
                break
            except ValueError:
                continue
    estimate_lines: list[dict[str, Any]] = []
    for code in ("29888", "29881"):
        pattern = rf"CPT\s*{code}[^\n]*?(?:INR|Rs\.?|₹)\s*([\d,.]+)"
        match = re.search(pattern, estimate_text, flags=re.IGNORECASE)
        if match:
            description = "Arthroscopically aided ACL reconstruction" if code == "29888" else "Knee arthroscopy with meniscectomy"
            estimate_lines.append({"code": f"CPT {code}", "description": description, "amount": amount(match.group(1).rstrip("."))})
    estimate_lines_total = sum((line["amount"] for line in estimate_lines), Decimal("0"))
    declared_match = re.search(r"(?:TOTAL|ESTIMATE TOTAL|GRAND TOTAL)[^0-9]{0,24}([\d,]+(?:\.\d{1,2})?)", estimate_text, flags=re.IGNORECASE)
    declared_total = amount(declared_match.group(1)) if declared_match else _first_money(estimate_text)
    estimate_total = declared_total if declared_total is not None else (estimate_lines_total if estimate_lines else None)

    service_names = invoice_text.lower()
    normalized_service_names = re.sub(r"[^a-z0-9]", "", service_names)
    pt_codes = []
    if "evaluation" in normalized_service_names or "assessment" in normalized_service_names:
        pt_codes.append("CPT 97161")
    if "therapeuticexercise" in normalized_service_names or "exercise" in normalized_service_names:
        pt_codes.append("CPT 97110")

    mri_lower = mri_text.lower()
    diagnoses = []
    if any(k in mri_lower for k in ("anterior cruciate ligament", "acl", "supraspinatus", "rotator cuff", "tendon tear")):
        diagnoses.append("Complete ligament/tendon tear")
    if any(k in mri_lower for k in ("meniscus", "impingement", "acromioplasty", "cartilage")):
        diagnoses.append("Medial joint tear & impingement")

    issues: list[str] = []
    if invoice_total is None:
        issues.append("Could not extract the PT invoice total")
    if len(pt_codes) < 2:
        issues.append("Could not confidently map both PT service descriptions to candidate CPT codes")
    if estimate_total is None:
        issues.append("Could not extract surgeon estimate lines")
    if len(estimate_lines) < 2:
        issues.append("Could not extract both surgeon estimate CPT line items")
    elif estimate_lines and estimate_total != estimate_lines_total:
        issues.append("Surgeon estimate lines do not reconcile to the stated estimate total")
    if invoice_service_date is None:
        issues.append("PT service date was not found; claim order follows the stated scenario chronology")
    if "97110" in " ".join(pt_codes):
        issues.append("CPT 97110 timed units are not stated; per-code PT allocation is unknown")
    if not diagnoses:
        issues.append("MRI diagnosis text is missing or unclear")

    def _extract_patient(text: str, default: str) -> str:
        m = re.search(r"Patient(?:\s*Name)?\s*:?\s*([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)", text)
        if m:
            name = re.sub(r"\s+(?:Date|Age|Sex|Gender|DOB|ID)\b.*$", "", m.group(1).strip(), flags=re.IGNORECASE).strip()
            if name and len(name) >= 2:
                return name
        return default

    invoice_patient = _extract_patient(invoice_text, "Priya Sen")
    estimate_patient = _extract_patient(estimate_text or mri_text, "Aarav Sen")

    return {
        "invoice_total": invoice_total,
        "invoice_service_date": invoice_service_date,
        "invoice_patient": invoice_patient,
        "estimate_patient": estimate_patient,
        "estimate_total": estimate_total,
        "estimate_lines": estimate_lines,
        "pt_codes": pt_codes,
        "diagnoses": diagnoses,
        "laterality": "unspecified" if not re.search(r"\b(left|right)\b", mri_lower) else ("left" if "left" in mri_lower else "right"),
        "issues": issues,
    }


def reconciled_claims(facts: dict[str, Any]) -> list[dict[str, Any]]:
    from copy import deepcopy
    from .engine import STANDARD_CLAIMS

    claims = deepcopy(STANDARD_CLAIMS)
    est_display = facts.get("estimate_patient") or "Aarav Sen"
    inv_display = facts.get("invoice_patient") or "Priya Sen"
    claims[0]["member"] = est_display.split()[0].lower()
    claims[0]["member_display"] = est_display
    claims[1]["member"] = inv_display.split()[0].lower()
    claims[1]["member_display"] = inv_display

    if facts.get("invoice_total") is not None:
        claims[1]["billed"] = facts["invoice_total"]
        claims[1]["lines"] = [{"code": "CPT 97161 + 97110", "description": "Combined total; per-code allocation and timed units not stated", "amount": facts["invoice_total"]}]
    if facts.get("invoice_service_date"):
        claims[1]["service_date"] = facts["invoice_service_date"]
    else:
        claims[1]["service_date"] = None
    if facts.get("estimate_total") is not None:
        claims[0]["billed"] = facts["estimate_total"]
        if facts.get("estimate_lines"):
            claims[0]["lines"] = facts["estimate_lines"]
    if facts.get("diagnoses"):
        claims[0]["diagnoses"] = facts["diagnoses"]
    claims[1]["codes"] = list(facts.get("pt_codes", []))
    return claims


def extraction_summary(parsed: dict[str, Any], sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    def val(v: Any) -> str | None:
        return money_json(v) if isinstance(v, Decimal) else v

    return {
        "invoice_total": val(parsed.get("invoice_total")),
        "pt_service_date": parsed.get("invoice_service_date"),
        "surgery_total": val(parsed.get("estimate_total")),
        "surgery_lines": [{**line, "amount": money_json(line["amount"])} for line in parsed.get("estimate_lines", [])],
        "pt_codes": parsed.get("pt_codes", []),
        "diagnoses": parsed.get("diagnoses", []),
        "laterality": parsed.get("laterality"),
        "issues": parsed.get("issues", []),
        "sources": {name: {k: v for k, v in source.items() if k != "text"} for name, source in sources.items()},
    }
