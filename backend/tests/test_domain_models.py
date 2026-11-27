import pytest
from pydantic import ValidationError

from app.domain import Case, Claim, ClaimLine, ClaimStatus, CoverageRole, Household, Member, PlanTerms, Policy, PolicyCoverage


def terms():
    return PlanTerms(deductible_paise=2_000_000, coinsurance_rate="0.2", out_of_pocket_cap_paise=10_000_000)


def test_domain_supports_arbitrary_household_and_claims_in_integer_paise():
    members = [Member(id=f"m{i}", relationship="adult") for i in range(1, 4)]
    policy = Policy(
        id="p1", insurer_name="Example", policyholder_member_id="m1",
        covered_members=[PolicyCoverage(member_id="m1", role=CoverageRole.EMPLOYEE),
                         PolicyCoverage(member_id="m2", role=CoverageRole.DEPENDENT)],
        terms=terms(),
    )
    claim = Claim(id="c1", member_id="m2", status=ClaimStatus.INCURRED,
                  lines=[ClaimLine(description="service", billed_paise=12345)])
    case = Case(household=Household(members=members), policies=[policy], claims=[claim], user_question="Estimate my share")
    assert case.claims[0].billed_paise == 12345
    assert case.claims[0].allowed_paise == 12345
    assert len(case.household.members) == 3


def test_case_rejects_unknown_member_references_and_duplicate_ids():
    with pytest.raises(ValidationError):
        Household(members=[Member(id="same"), Member(id="same")])

    policy = Policy(id="p", insurer_name="Insurer", policyholder_member_id="m1",
                    covered_members=[PolicyCoverage(member_id="m1", role="employee")], terms=terms())
    with pytest.raises(ValidationError, match="unknown member"):
        Case(household=Household(members=[Member(id="m1")]), policies=[policy],
             claims=[Claim(id="c", member_id="missing", status="upcoming",
                           lines=[ClaimLine(description="x", billed_paise=1)])], user_question="who pays?")


def test_plan_terms_reject_float_money_and_invalid_rates():
    with pytest.raises(ValidationError):
        PlanTerms(deductible_paise=1.25, coinsurance_rate="0.2", out_of_pocket_cap_paise=100)
    with pytest.raises(ValidationError):
        PlanTerms(deductible_paise=0, coinsurance_rate="1.1", out_of_pocket_cap_paise=100)
