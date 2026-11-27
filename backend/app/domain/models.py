"""Validated domain schema shared by extraction, COB, and presentation layers.

All monetary values use integer paise so API and arithmetic layers cannot
silently introduce binary floating-point rounding.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DomainModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CoverageRole(StrEnum):
    EMPLOYEE = "employee"
    DEPENDENT = "dependent"


class ClaimStatus(StrEnum):
    INCURRED = "incurred"
    UPCOMING = "upcoming"


class Member(DomainModel):
    id: str
    display_name: str | None = None
    relationship: str | None = None
    date_of_birth: date | None = None


class PolicyCoverage(DomainModel):
    member_id: str
    role: CoverageRole


class PlanTerms(DomainModel):
    deductible_paise: int = Field(ge=0)
    family_deductible_paise: int | None = Field(default=None, ge=0)
    coinsurance_rate: Decimal = Field(ge=0, le=1)
    copay_paise: int = Field(default=0, ge=0)
    out_of_pocket_cap_paise: int = Field(ge=0)
    family_out_of_pocket_cap_paise: int | None = Field(default=None, ge=0)
    network_status: str | None = None
    authorization_required_cpts: set[str] = Field(default_factory=set)
    covered_services: set[str] = Field(default_factory=set)
    excluded_services: set[str] = Field(default_factory=set)
    secondary_mode: str = "standard"


class Policy(DomainModel):
    id: str
    insurer_name: str
    policyholder_member_id: str
    covered_members: list[PolicyCoverage] = Field(min_length=1)
    effective_date: date | None = None
    terms: PlanTerms

    @model_validator(mode="after")
    def policyholder_is_covered(self) -> "Policy":
        if self.policyholder_member_id not in {c.member_id for c in self.covered_members}:
            raise ValueError("policyholder must appear in covered_members")
        return self


class ClaimLine(DomainModel):
    cpt: str | None = None
    description: str
    quantity: Decimal | None = Field(default=None, gt=0)
    units: str | None = None
    billed_paise: int = Field(ge=0)
    allowed_paise: int | None = Field(default=None, ge=0)
    covered: bool | None = None

    @model_validator(mode="after")
    def default_allowed_to_billed(self) -> "ClaimLine":
        if self.allowed_paise is None:
            self.allowed_paise = self.billed_paise
        return self


class DocumentFact(DomainModel):
    field: str
    value: Any
    confidence: Decimal = Field(ge=0, le=1)
    source_file: str
    page: int | None = Field(default=None, ge=1)
    snippet: str | None = None


class Claim(DomainModel):
    id: str
    member_id: str
    provider: str | None = None
    service_date: date | None = None
    status: ClaimStatus
    lines: list[ClaimLine] = Field(min_length=1)
    diagnoses: list[str] = Field(default_factory=list)

    @property
    def billed_paise(self) -> int:
        return sum(line.billed_paise for line in self.lines)

    @property
    def allowed_paise(self) -> int:
        return sum(line.allowed_paise or 0 for line in self.lines)


class Household(DomainModel):
    members: list[Member] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_member_ids(self) -> "Household":
        ids = [member.id for member in self.members]
        if len(ids) != len(set(ids)):
            raise ValueError("member IDs must be unique")
        return self


class AccumulatorPool(DomainModel):
    deductible_met_paise: int = Field(default=0, ge=0)
    out_of_pocket_used_paise: int = Field(default=0, ge=0)


class Case(DomainModel):
    household: Household
    policies: list[Policy] = Field(min_length=1)
    claims: list[Claim] = Field(default_factory=list)
    extracted_documents: list[DocumentFact] = Field(default_factory=list)
    user_question: str
    assumptions: list[str] = Field(default_factory=list)
    flags: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def references_are_valid(self) -> "Case":
        members = {member.id for member in self.household.members}
        for policy in self.policies:
            if policy.policyholder_member_id not in members:
                raise ValueError(f"unknown policyholder member: {policy.policyholder_member_id}")
            unknown = {c.member_id for c in policy.covered_members} - members
            if unknown:
                raise ValueError(f"policy references unknown members: {sorted(unknown)}")
        for claim in self.claims:
            if claim.member_id not in members:
                raise ValueError(f"claim references unknown member: {claim.member_id}")
        return self
