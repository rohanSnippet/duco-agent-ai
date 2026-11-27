from __future__ import annotations

from collections import defaultdict
from typing import Any


class MockInsurer:
    """Stateful in-process stand-in for one insurer's three mock endpoints."""

    def __init__(self, plan_id: str, scenario: str = "standard") -> None:
        self.plan_id = plan_id
        self.scenario = scenario
        self.calls: list[dict[str, Any]] = []
        self.auth_attempts: defaultdict[str, int] = defaultdict(int)
        self.claim_ids: set[str] = set()

    def eligibility(self, member_token: str) -> dict[str, Any]:
        result = {"plan": self.plan_id, "member_token": member_token, "status": "active", "coverage": "employee_or_spouse_dependent"}
        self.calls.append({"endpoint": "eligibility", "result": result})
        return result

    def authorization(self, claim_id: str, codes: list[str], missing: list[str]) -> dict[str, Any]:
        self.auth_attempts[claim_id] += 1
        surgical = any(code in ("CPT 29888", "CPT 29881") for code in codes)
        if not surgical:
            status, requested, denial_reason = "not_required", [], None
        elif self.scenario == "additional-info" and self.plan_id == "A":
            status, requested, denial_reason = "additional_info_needed", ["conservative_treatment_history", "planned_surgery_date"], None
        elif self.scenario == "denial" and self.plan_id == "B":
            # Simulates a payer denial when conservative-treatment documentation is absent
            status, requested, denial_reason = "denied", ["conservative_treatment_history"], "Medical necessity not established: no documented conservative treatment prior to surgery request."
        else:
            status, requested, denial_reason = "required_draft_ready", [], None
        result = {
            "plan": self.plan_id,
            "claim_id": claim_id,
            "status": status,
            "codes": codes,
            "required_documents": requested,
            "still_missing": missing if requested else [],
            "denial_reason": denial_reason,
            "submission_status": "not_submitted",
        }
        self.calls.append({"endpoint": "authorization", "result": result})
        return result

    def adjudicate(self, claim_id: str, amount: str) -> dict[str, Any]:
        duplicate = claim_id in self.claim_ids
        self.claim_ids.add(claim_id)
        result = {"plan": self.plan_id, "claim_id": claim_id, "status": "duplicate_rejected" if duplicate else "simulated_processed", "submitted_amount": amount}
        self.calls.append({"endpoint": "claims", "result": result})
        return result


class InsurerPair:
    def __init__(self, scenario: str = "standard") -> None:
        self.plans = {plan: MockInsurer(plan, scenario) for plan in ("A", "B")}

    def for_plan(self, plan: str) -> MockInsurer:
        return self.plans[plan]

    def trace(self) -> list[dict[str, Any]]:
        return [
            {"plan": plan, **call}
            for plan in ("A", "B")
            for call in self.plans[plan].calls
        ]
