from datetime import date

import pytest

from app.cob import AccumulatorState, COBOptions, ClarificationRequired, adjudicate_claim, determine_payer_order
from app.domain import Claim, ClaimLine, CoverageRole, Household, Member, PlanTerms, Policy, PolicyCoverage


def make_plan(pid, member, role, *, effective=None, deductible=2_000_000, coinsurance="0.2", cap=10_000_000):
    return Policy(id=pid, insurer_name=pid, policyholder_member_id=member,
                  covered_members=[PolicyCoverage(member_id=member, role=role)],
                  effective_date=effective,
                  terms=PlanTerms(deductible_paise=deductible, coinsurance_rate=coinsurance,
                                  out_of_pocket_cap_paise=cap))


def test_employee_policy_is_primary_and_payments_reconcile():
    household = Household(members=[Member(id="m1")])
    policies = [make_plan("primary", "m1", "employee"), make_plan("secondary", "m1", "dependent", deductible=1_000_000, coinsurance="0.1")]
    claim = Claim(id="c1", member_id="m1", status="incurred", lines=[ClaimLine(description="care", billed_paise=30_000_000)])
    result = adjudicate_claim(claim, policies, household)
    assert (result["primary_plan"], result["secondary_plan"]) == ("primary", "secondary")
    assert result["primary_paid_paise"] + result["secondary_paid_paise"] + result["patient_share_paise"] == 30_000_000
    assert result["secondary_paid_paise"] <= result["primary_member_share_paise"]


def test_longer_in_force_breaks_tied_roles_and_unresolved_tie_asks():
    household = Household(members=[Member(id="m1")])
    plans = [make_plan("older", "m1", "dependent", effective=date(2020, 1, 1)),
             make_plan("newer", "m1", "dependent", effective=date(2022, 1, 1))]
    assert determine_payer_order("m1", plans, household)[0].id == "older"
    with pytest.raises(ClarificationRequired):
        determine_payer_order("m1", [make_plan("x", "m1", "dependent"), make_plan("y", "m1", "dependent")], household)


def test_family_accumulator_shares_pool_across_members_for_same_policy():
    household = Household(members=[Member(id="m1"), Member(id="m2")])
    p1 = Policy(id="employee", insurer_name="E", policyholder_member_id="m1",
                covered_members=[PolicyCoverage(member_id="m1", role="employee"), PolicyCoverage(member_id="m2", role="dependent")],
                terms=PlanTerms(deductible_paise=1_000_000, family_deductible_paise=3_000_000,
                                coinsurance_rate="0", out_of_pocket_cap_paise=10_000_000))
    p2 = Policy(id="other", insurer_name="O", policyholder_member_id="m2",
                covered_members=[PolicyCoverage(member_id="m2", role="employee"), PolicyCoverage(member_id="m1", role="dependent")],
                terms=PlanTerms(deductible_paise=0, coinsurance_rate="0", out_of_pocket_cap_paise=10_000_000))
    state = AccumulatorState()
    for member in ("m1", "m2"):
        claim = Claim(id=member, member_id=member, status="incurred", lines=[ClaimLine(description="care", billed_paise=2_000_000)])
        adjudicate_claim(claim, [p1, p2], household, state=state, options=COBOptions(deductible_mode="family"))
    assert state.families["employee"].deductible_met_paise == 3_000_000
