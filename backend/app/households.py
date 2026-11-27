"""Stateless review of a locally supplied household case."""
from datetime import date
from itertools import permutations
import json
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .domain import Case
from .cob import AccumulatorState, COBOptions, ClarificationRequired, adjudicate_claim

router = APIRouter(prefix="/api/households")
SAMPLE_PATH = Path(__file__).resolve().parents[2] / "fixtures" / "sample-case.json"


class Review(BaseModel):
    case: Case
    deductible_mode: Literal["individual", "family"] = "individual"
    order: Literal["chronological", "input", "best"] = "chronological"
    secondary_accumulator_credit: Literal["as_if_primary", "paid_only"] = "as_if_primary"


@router.get("/sample", response_model=Case)
def sample():
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


@router.post("/review")
def review(request: Review):
    case = request.case
    claims = case.claims
    if request.order == "best" and len(claims) > 6:
        raise HTTPException(422, "Compare up to six claims at a time.")
    if request.order == "chronological":
        claims = sorted(claims, key=lambda c: c.service_date or date.max)
    options = COBOptions(deductible_mode=request.deductible_mode,
                         secondary_accumulator_credit=request.secondary_accumulator_credit)
    orders = permutations(claims) if request.order == "best" else [claims]
    best = None
    comparisons = []
    for sequence in orders:
        state = AccumulatorState()
        try:
            rows = [adjudicate_claim(c, case.policies, case.household, state=state, options=options)
                    for c in sequence]
        except ClarificationRequired as exc:
            return {"status": "clarify", "questions": [str(exc)]}
        total = sum(row["patient_share_paise"] for row in rows)
        comparisons.append({"order": [c.id for c in sequence], "patient_paise": total})
        if best is None or total < best["patient_paise"]:
            best = {"claims": rows, "patient_paise": total}
    return {"status": "done", **best, "comparisons": comparisons,
            "label": "Illustrative, not an insurer decision"}
