from pathlib import Path

from PIL import Image

from app.extraction import _deskew, extract_image, extract_pdf, parse_claim_facts, reconciled_claims


FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


def test_preprocessing_corrects_small_rotation_in_scanned_images():
    rotated = Image.open(FIXTURES / "priya_pt_invoice.png").convert("L").rotate(3, expand=True, fillcolor=255)
    corrected = _deskew(rotated)
    assert corrected.size != rotated.size


def test_real_fixture_images_are_ocr_processed_and_reconciled_without_text_replay():
    invoice = extract_image((FIXTURES / "priya_pt_invoice.png").read_bytes(), expected_kind="invoice")
    estimate = extract_image((FIXTURES / "surgeon_estimate.png").read_bytes(), expected_kind="estimate")
    mri = extract_pdf((FIXTURES / "aarav_mri_report.pdf").read_bytes())

    assert invoice["method"] == "rapidocr"
    assert estimate["method"] == "rapidocr"
    assert mri["method"] == "pymupdf"
    assert "CPT 29888" in estimate["text"]
    assert "CPT 29881" in estimate["text"]

    facts = parse_claim_facts(invoice["text"], mri["text"], estimate["text"])
    claims = reconciled_claims(facts)
    assert facts["invoice_total"] == 30000
    assert facts["estimate_total"] == 450000
    assert len(facts["estimate_lines"]) == 2
    assert facts["pt_codes"] == ["CPT 97161", "CPT 97110"]
    assert sum(line["amount"] for line in facts["estimate_lines"]) == facts["estimate_total"]
    assert claims[1]["billed"] == facts["invoice_total"]


def test_missing_pt_service_descriptions_do_not_reuse_default_codes():
    facts = parse_claim_facts(
        "Total due: INR 30,000",
        "Complete ACL tear. Medial meniscus tear.",
        "CPT 29888 ACL reconstruction INR 350,000\nCPT 29881 Meniscectomy INR 100,000\nTOTAL INR 450,000",
    )
    claims = reconciled_claims(facts)
    assert facts["pt_codes"] == []
    assert claims[1]["codes"] == []
    assert any("candidate CPT codes" in issue for issue in facts["issues"])
