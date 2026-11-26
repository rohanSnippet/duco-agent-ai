from decimal import Decimal

from app.engine import run_cob, validate_cob


def by_id(result, claim_id):
    return next(row for row in result["results"] if row["id"] == claim_id)


def test_assessment_default_arithmetic_reconciles():
    result = run_cob()
    surgery = by_id(result, "aarav-acl-surgery")
    therapy = by_id(result, "priya-pt")
    assert surgery["primary_payment"] == "396000.00"
    assert surgery["secondary_payment"] == "54000.00"
    assert surgery["patient_share"] == "0.00"
    assert therapy["primary_payment"] == "8000.00"
    assert therapy["secondary_payment"] == "18000.00"
    assert therapy["patient_share"] == "4000.00"
    assert result["patient_total"] == "4000.00"
    assert validate_cob(result) == []


def test_family_accumulators_and_claim_order_are_visible_and_change_results():
    chronology = run_cob(family_mode=True, claim_order="chronological")
    surgery_first = run_cob(family_mode=True, claim_order="surgery-first")
    assert chronology["accumulator_trace"][0]["claim_id"] == "priya-pt"
    assert surgery_first["accumulator_trace"][0]["claim_id"] == "aarav-acl-surgery"
    assert chronology["accumulator_trace"][1]["primary"]["before"]["deductible_used"] == "10000.00"
    assert chronology["accumulator_trace"][1]["secondary"]["before"]["deductible_used"] == "20000.00"
    assert surgery_first["accumulator_trace"][1]["primary"]["before"]["deductible_used"] == "20000.00"
    assert surgery_first["accumulator_trace"][1]["secondary"]["before"]["deductible_used"] == "10000.00"
    assert by_id(surgery_first, "priya-pt")["patient_share"] == "0.00"
    assert by_id(chronology, "priya-pt")["patient_share"] == "4000.00"
    assert validate_cob(chronology) == []
    assert validate_cob(surgery_first) == []


def test_out_of_pocket_cap_limits_primary_member_share():
    result = run_cob(
        claims=[{
            "id": "cap-test", "member": "priya", "description": "PT", "service_date": "2026-10-15",
            "billed": Decimal("30000"), "codes": ["CPT 97161"], "diagnoses": [],
            "lines": [{"code": "CPT 97161", "description": "PT", "amount": Decimal("30000")}],
        }],
        initial_accumulators={"A:priya": {"deductible_used": Decimal("20000"), "oop_used": Decimal("99000")}},
    )
    claim = result["results"][0]
    assert claim["primary_member_share_before_cob"] == "1000.00"
    assert claim["patient_share"] == "0.00"
    assert validate_cob(result) == []


def test_negative_or_duplicate_payment_invariant_is_reported():
    result = run_cob()
    result["results"][0]["secondary_payment"] = "54001.00"
    assert validate_cob(result)


def test_cob_uses_only_two_distinct_known_payer_plans():
    order = {"aarav": {"primary": "A", "secondary": "B"}}
    result = run_cob(payer_order=order)
    surgery = by_id(result, "aarav-acl-surgery")
    assert surgery["primary_plan"] == "A"
    assert surgery["secondary_plan"] == "B"
    assert result["assumptions"]["payer_order"]["aarav"] == order["aarav"]

    try:
        run_cob(payer_order={"aarav": {"primary": "A", "secondary": "A"}})
    except ValueError as exc:
        assert "two distinct known plans" in str(exc)
    else:
        raise AssertionError("duplicate payer plans must be rejected")
