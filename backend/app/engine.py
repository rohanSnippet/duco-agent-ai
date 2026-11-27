from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .money import ZERO, amount, money_json


@dataclass(frozen=True)
class PlanTerms:
    plan_id: str
    name: str
    deductible: Decimal
    coinsurance: Decimal
    oop_cap: Decimal


TERMS = {
    "A": PlanTerms("A", "Insurer1 / Plan A", Decimal("20000"), Decimal("0.20"), Decimal("100000")),
    "B": PlanTerms("B", "Insurer2 / Plan B", Decimal("10000"), Decimal("0.10"), Decimal("75000")),
}

MEMBERS = {
    "aarav": {"own_plan": "B", "other_plan": "A", "display_name": "Aarav Sen"},
    "priya": {"own_plan": "A", "other_plan": "B", "display_name": "Priya Sen"},
}

STANDARD_CLAIMS: list[dict[str, Any]] = [
    {
        "id": "aarav-acl-surgery",
        "member": "aarav",
        "description": "ACL reconstruction and meniscectomy",
        "service_date": None,
        "billed": Decimal("450000"),
        "codes": ["CPT 29888", "CPT 29881"],
        "lines": [
            {"code": "CPT 29888", "description": "Arthroscopically aided ACL reconstruction", "amount": Decimal("350000")},
            {"code": "CPT 29881", "description": "Knee arthroscopy with meniscectomy", "amount": Decimal("100000")},
        ],
        "diagnoses": ["Complete ACL tear", "Medial meniscus tear"],
    },
    {
        "id": "priya-pt",
        "member": "priya",
        "description": "Physical therapy evaluation and therapeutic exercise",
        "service_date": "2026-10-15",
        "billed": Decimal("30000"),
        "codes": ["CPT 97161", "CPT 97110"],
        "lines": [{"code": "CPT 97161 + 97110", "description": "Combined invoice total; per-code allocation and timed units not stated", "amount": Decimal("30000")}],
        "diagnoses": ["Chronic back pain (invoice description; exact ICD-10 not supplied)"],
    },
]


def primary_and_secondary(member: str, claim: dict[str, Any] | None = None) -> tuple[str, str]:
    if member in MEMBERS:
        details = MEMBERS[member]
        return details["own_plan"], details["other_plan"]
    if claim and claim.get("own_plan") and claim.get("other_plan"):
        return claim["own_plan"], claim["other_plan"]
    if claim and ("surgery" in claim.get("id", "") or "arthroscop" in claim.get("description", "").lower()):
        return "B", "A"
    return "A", "B"


def _household_token(claims: list) -> str:
    """Derive a stable, case-independent token for the family accumulator key."""
    members = sorted({c.get("member", "") for c in claims})
    return ":".join(members) if members else "shared"


def _accumulator_key(plan_id: str, member: str, family_mode: bool, household_token: str = "sen-household") -> str:
    return f"{plan_id}:family:{household_token}" if family_mode else f"{plan_id}:{member}"


def _member_liability(
    billed: Decimal,
    terms: PlanTerms,
    accumulator: dict[str, Decimal],
) -> dict[str, Decimal]:
    deductible_before = accumulator["deductible_used"]
    oop_before = accumulator["oop_used"]
    deductible_remaining = max(ZERO, terms.deductible - deductible_before)
    deductible_applied = min(billed, deductible_remaining)
    post_deductible = billed - deductible_applied
    coinsurance = post_deductible * terms.coinsurance
    raw_member_share = deductible_applied + coinsurance
    oop_room = max(ZERO, terms.oop_cap - oop_before)
    member_share = min(raw_member_share, oop_room)
    insurer_benefit = billed - member_share

    # This demo treats each plan's own normal adjudication as consuming that plan's
    # annual accumulators, even when COB means the member does not ultimately pay it.
    accumulator["deductible_used"] += deductible_applied
    accumulator["oop_used"] += member_share
    return {
        "deductible_before": deductible_before,
        "oop_before": oop_before,
        "deductible_applied": deductible_applied,
        "coinsurance": coinsurance,
        "member_share": member_share,
        "insurer_benefit": insurer_benefit,
        "deductible_after": accumulator["deductible_used"],
        "oop_after": accumulator["oop_used"],
    }


def run_cob(
    claims: list[dict[str, Any]] | None = None,
    *,
    family_mode: bool = False,
    claim_order: str = "chronological",
    initial_accumulators: dict[str, dict[str, Decimal]] | None = None,
) -> dict[str, Any]:
    """Run the explicitly illustrative, non-duplicating mock COB model."""
    work = [dict(claim) for claim in (claims or STANDARD_CLAIMS)]
    if claim_order == "surgery-first":
        work.sort(key=lambda c: ("surgery" not in c.get("id", "") and "arthroscop" not in c.get("description", "").lower(), c["service_date"]))
    else:
        work.sort(key=lambda c: (c.get("service_date") or "9999-12-31", 0 if ("pt" in c.get("id", "") or "therapy" in c.get("description", "").lower()) else 1, c["id"]))

    # Derive a stable household token from the actual members in the claim set.
    household_token = _household_token(work)
    active_members = set(MEMBERS.keys()) | {c["member"] for c in work}
    accumulators: dict[str, dict[str, Decimal]] = {}
    for plan_id in TERMS:
        for member in active_members:
            key = _accumulator_key(plan_id, member, family_mode, household_token)
            initial = (initial_accumulators or {}).get(key, {})
            accumulators[key] = {
                "deductible_used": amount(initial.get("deductible_used", 0)),
                "oop_used": amount(initial.get("oop_used", 0)),
            }

    results: list[dict[str, Any]] = []
    ledger_trace: list[dict[str, Any]] = []
    for claim in work:
        billed = amount(claim["billed"])
        member = claim["member"]
        primary_id, secondary_id = primary_and_secondary(member, claim)
        primary_key = _accumulator_key(primary_id, member, family_mode, household_token)
        secondary_key = _accumulator_key(secondary_id, member, family_mode, household_token)

        primary_before = dict(accumulators[primary_key])
        primary = _member_liability(billed, TERMS[primary_id], accumulators[primary_key])
        secondary_before = dict(accumulators[secondary_key])
        secondary = _member_liability(billed, TERMS[secondary_id], accumulators[secondary_key])

        primary_payment = primary["insurer_benefit"]
        secondary_payment = min(primary["member_share"], secondary["insurer_benefit"])
        patient_share = primary["member_share"] - secondary_payment
        total = primary_payment + secondary_payment + patient_share
        member_display = claim.get("member_display") or MEMBERS.get(member, {}).get("display_name") or member.title()
        result = {
            "id": claim["id"],
            "member": member,
            "member_name": member_display,
            "description": claim["description"],
            "service_date": claim["service_date"],
            "codes": claim["codes"],
            "diagnoses": claim["diagnoses"],
            "billed": money_json(billed),
            "allowed": money_json(billed),
            "primary_plan": primary_id,
            "secondary_plan": secondary_id,
            "primary_payment": money_json(primary_payment),
            "primary_member_share_before_cob": money_json(primary["member_share"]),
            "secondary_normal_benefit": money_json(secondary["insurer_benefit"]),
            "secondary_payment": money_json(secondary_payment),
            "patient_share": money_json(patient_share),
            "total_reconciled": money_json(total),
            "lines": [{**line, "amount": money_json(amount(line["amount"]))} for line in claim["lines"]],
            "plan_calculations": {
                primary_id: {key: money_json(value) for key, value in primary.items()},
                secondary_id: {key: money_json(value) for key, value in secondary.items()},
            },
        }
        results.append(result)
        ledger_trace.append({
            "claim_id": claim["id"],
            "order_index": len(ledger_trace) + 1,
            "mode": "family" if family_mode else "individual",
            "primary": {
                "plan": primary_id,
                "accumulator_key": primary_key,
                "before": {k: money_json(v) for k, v in primary_before.items()},
                "after": {"deductible_used": money_json(primary["deductible_after"]), "oop_used": money_json(primary["oop_after"])},
            },
            "secondary": {
                "plan": secondary_id,
                "accumulator_key": secondary_key,
                "before": {k: money_json(v) for k, v in secondary_before.items()},
                "after": {"deductible_used": money_json(secondary["deductible_after"]), "oop_used": money_json(secondary["oop_after"])},
            },
            "reconciles": total == billed,
        })

    grand_total = sum((amount(claim["billed"]) for claim in work), ZERO)
    patient_total = sum((amount(result["patient_share"]) for result in results), ZERO)
    insurer_total = grand_total - patient_total
    return {
        "family_mode": family_mode,
        "claim_order": claim_order,
        "results": results,
        "accumulator_trace": ledger_trace,
        "grand_total": money_json(grand_total),
        "patient_total": money_json(patient_total),
        "insurer_total": money_json(insurer_total),
        "assumptions": {
            "deductible_mode": "family" if family_mode else "individual",
            "claim_order": claim_order,
            "each_plan_applies_its_own_normal_benefit_to_the_full_allowed_charge": True,
            "secondary_payment_cap": "lesser of primary member share and secondary normal benefit",
            "accumulators_advance_by_each_plan_normal_adjudication": True,
        },
    }


def validate_cob(calculation: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for claim in calculation["results"]:
        paid = sum((amount(claim[k]) for k in ("primary_payment", "secondary_payment", "patient_share")), ZERO)
        if paid != amount(claim["allowed"]):
            errors.append(f"{claim['id']}: payments do not reconcile to allowed amount")
        if amount(claim["secondary_payment"]) > amount(claim["primary_member_share_before_cob"]):
            errors.append(f"{claim['id']}: secondary payment exceeds primary member share")
        if min(amount(claim[k]) for k in ("primary_payment", "secondary_payment", "patient_share")) < ZERO:
            errors.append(f"{claim['id']}: negative payment")
    return errors
