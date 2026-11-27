"""Pure deterministic COB rules over general household domain objects."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal

from ..domain import Claim, CoverageRole, Household, Policy


class ClarificationRequired(ValueError):
    """The available policy facts do not determine a safe payer order."""


@dataclass(frozen=True)
class COBOptions:
    deductible_mode: Literal["individual", "family"] = "individual"
    secondary_accumulator_credit: Literal["as_if_primary", "paid_only"] = "as_if_primary"
    secondary_mode: Literal["standard", "non_duplication"] = "standard"
    order: Literal["input", "chronological"] = "chronological"


@dataclass
class Accumulator:
    deductible_met_paise: int = 0
    oop_used_paise: int = 0


@dataclass
class AccumulatorState:
    members: dict[tuple[str, str], Accumulator] = field(default_factory=dict)
    families: dict[str, Accumulator] = field(default_factory=dict)

    def get(self, plan: Policy, member_id: str, mode: str) -> Accumulator:
        if mode == "family":
            return self.families.setdefault(plan.id, Accumulator())
        return self.members.setdefault((plan.id, member_id), Accumulator())


def determine_payer_order(member_id: str, policies: list[Policy], household: Household) -> tuple[Policy, Policy, str]:
    """Apply employee-first, then longer-in-force; ask when facts remain tied."""
    covering = [p for p in policies if any(c.member_id == member_id for c in p.covered_members)]
    if len(covering) != 2:
        raise ClarificationRequired(f"Member {member_id} must have exactly two active coverages to coordinate benefits")
    roles = {p.id: next(c.role for c in p.covered_members if c.member_id == member_id) for p in covering}
    employee = [p for p in covering if roles[p.id] == CoverageRole.EMPLOYEE]
    dependent = [p for p in covering if roles[p.id] == CoverageRole.DEPENDENT]
    if len(employee) == 1 and len(dependent) == 1:
        return employee[0], dependent[0], "employee_coverage_primary"
    # The birthday rule can only be safely used when both policies establish
    # this member as a dependent child and both policyholders' birthdays exist.
    member = next((m for m in household.members if m.id == member_id), None)
    if member and (member.relationship or "").lower() in {"child", "dependent child"} and len(dependent) == 2:
        holders = [next(m for m in household.members if m.id == p.policyholder_member_id) for p in covering]
        if all(h.date_of_birth for h in holders):
            ranked = sorted(zip(covering, holders), key=lambda pair: (pair[1].date_of_birth.month, pair[1].date_of_birth.day))
            if (ranked[0][1].date_of_birth.month, ranked[0][1].date_of_birth.day) != (ranked[1][1].date_of_birth.month, ranked[1][1].date_of_birth.day):
                return ranked[0][0], ranked[1][0], "dependent_child_birthday_rule"
    if all(p.effective_date for p in covering) and covering[0].effective_date != covering[1].effective_date:
        primary, secondary = sorted(covering, key=lambda p: p.effective_date)
        return primary, secondary, "longer_in_force_tiebreaker"
    raise ClarificationRequired(f"Payer order for member {member_id} is ambiguous; confirm which coverage is primary")


def _normal_benefit(allowed: int, plan: Policy, member_id: str, state: AccumulatorState, options: COBOptions) -> dict[str, int]:
    terms = plan.terms
    pool = state.get(plan, member_id, options.deductible_mode)
    ded_limit = terms.family_deductible_paise if options.deductible_mode == "family" else terms.deductible_paise
    cap_limit = terms.family_out_of_pocket_cap_paise if options.deductible_mode == "family" else terms.out_of_pocket_cap_paise
    ded_limit = terms.deductible_paise if ded_limit is None else ded_limit
    cap_limit = terms.out_of_pocket_cap_paise if cap_limit is None else cap_limit
    before_ded, before_oop = pool.deductible_met_paise, pool.oop_used_paise
    ded = min(allowed, max(0, ded_limit - before_ded))
    coins = int((Decimal(allowed - ded) * terms.coinsurance_rate).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    raw_share = ded + coins + terms.copay_paise
    share = min(allowed, raw_share, max(0, cap_limit - before_oop))
    pool.deductible_met_paise += ded
    pool.oop_used_paise += share
    return {"deductible_before": before_ded, "oop_before": before_oop, "deductible_applied": ded,
            "coinsurance": coins, "member_share": share, "normal_benefit": allowed - share,
            "deductible_after": pool.deductible_met_paise, "oop_after": pool.oop_used_paise}


def adjudicate_claim(claim: Claim, policies: list[Policy], household: Household,
                     *, state: AccumulatorState | None = None, options: COBOptions = COBOptions()) -> dict:
    """Calculate one claim; all amounts are paise and exact payment sums reconcile."""
    accumulator_state = state or AccumulatorState()
    primary, secondary, rule = determine_payer_order(claim.member_id, policies, household)
    allowed = claim.allowed_paise
    p_calc = _normal_benefit(allowed, primary, claim.member_id, accumulator_state, options)
    s_calc = _normal_benefit(allowed, secondary, claim.member_id, accumulator_state, options)
    p_paid = p_calc["normal_benefit"]
    if "non_duplication" in (options.secondary_mode, secondary.terms.secondary_mode):
        s_paid = min(p_calc["member_share"], max(0, s_calc["normal_benefit"] - p_paid))
    else:
        s_paid = min(p_calc["member_share"], s_calc["normal_benefit"])
    if options.secondary_accumulator_credit == "paid_only":
        pool = accumulator_state.get(secondary, claim.member_id, options.deductible_mode)
        pool.deductible_met_paise -= s_calc["deductible_applied"]
        pool.oop_used_paise -= s_calc["member_share"]
        pool.deductible_met_paise += min(s_calc["deductible_applied"], s_paid)
        pool.oop_used_paise += min(s_calc["member_share"], s_paid)
        s_calc["deductible_after"] = pool.deductible_met_paise
        s_calc["oop_after"] = pool.oop_used_paise
    patient = allowed - p_paid - s_paid
    if min(p_paid, s_paid, patient) < 0 or s_paid > p_calc["member_share"] or p_paid + s_paid + patient != allowed:
        raise ArithmeticError("COB payment invariant failed")
    return {"claim_id": claim.id, "allowed_paise": allowed, "primary_plan": primary.id,
            "secondary_plan": secondary.id, "payer_rule": rule, "primary_paid_paise": p_paid,
            "primary_member_share_paise": p_calc["member_share"], "secondary_normal_benefit_paise": s_calc["normal_benefit"],
            "secondary_paid_paise": s_paid, "patient_share_paise": patient,
            "calculations": {primary.id: p_calc, secondary.id: s_calc},
            "illustrative_only": True, "label": "Illustrative, not an insurer decision"}

