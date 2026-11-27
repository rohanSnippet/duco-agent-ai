from __future__ import annotations

from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

load_dotenv()

from .households import router as households_router
from .intake import converse
from .investigation import router as investigation_router
from .agent import run_case
from .engine import TERMS
from .extraction import make_demo_files
from .insurers import InsurerPair


class Settings(BaseSettings):
    allowed_origin: str = "http://localhost:5173"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
app = FastAPI(title="DuCO-Agent", version="0.1.0", description="Local assessment demo with fictional insurer APIs")
app.include_router(households_router)
app.include_router(investigation_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.allowed_origin, "http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)
external_mock_services = {name: InsurerPair(name) for name in ("standard", "additional-info")}
MAX_FILE_BYTES = 12 * 1024 * 1024


class EligibilityRequest(BaseModel):
    member_token: str = Field(pattern=r"^M[12]$")


class AuthorizationRequest(BaseModel):
    claim_id: str
    codes: list[str]
    missing: list[str] = Field(default_factory=list)


class ClaimRequest(BaseModel):
    claim_id: str
    amount: str


def _validate_options(scenario: str, deductible_mode: str, claim_order: str) -> tuple[bool, str]:
    if scenario not in ("standard", "additional-info"):
        raise HTTPException(422, "scenario must be standard or additional-info")
    if deductible_mode not in ("individual", "family"):
        raise HTTPException(422, "deductible_mode must be individual or family")
    if claim_order not in ("chronological", "surgery-first"):
        raise HTTPException(422, "claim_order must be chronological or surgery-first")
    return deductible_mode == "family", claim_order


async def _read_upload(file: UploadFile, *, expected_suffixes: tuple[str, ...]) -> bytes:
    name = (file.filename or "").lower()
    if not name.endswith(expected_suffixes):
        raise HTTPException(415, f"Unsupported file type for {file.filename}; expected {', '.join(expected_suffixes)}")
    data = await file.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(413, f"{file.filename} exceeds the 12 MB limit")
    if not data:
        raise HTTPException(400, f"{file.filename} is empty")
    return data


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "app": "DuCO-Agent"}


@app.post("/api/analyze/demo")
def analyze_demo(
    scenario: str = Query("standard"),
    deductible_mode: str = Query("individual"),
    claim_order: str = Query("chronological"),
) -> dict[str, Any]:
    family_mode, order = _validate_options(scenario, deductible_mode, claim_order)
    return run_case(make_demo_files(), scenario=scenario, family_mode=family_mode, claim_order=order, demo=True)


app.post("/api/analyze")(converse)


@app.post("/api/analyze/legacy")
async def analyze_uploads(
    user_query: str = Form(...),
    deductible_mode: str = Form("individual"),
    claim_order: str = Form("chronological"),
    scenario: str = Form("standard"),
    priya_pt_invoice: UploadFile = File(...),
    aarav_mri_report: UploadFile = File(...),
    surgeon_estimate: UploadFile = File(...),
) -> dict[str, Any]:
    family_mode, order = _validate_options(scenario, deductible_mode, claim_order)
    query = user_query.encode("utf-8")
    if len(query) > 64_000:
        raise HTTPException(413, "user_query exceeds 64 KB")
    invoice = await _read_upload(priya_pt_invoice, expected_suffixes=(".png", ".jpg", ".jpeg"))
    mri = await _read_upload(aarav_mri_report, expected_suffixes=(".pdf",))
    estimate = await _read_upload(surgeon_estimate, expected_suffixes=(".png", ".jpg", ".jpeg"))
    bundle = {
        "priya_pt_invoice": invoice,
        "aarav_mri_report": mri,
        "surgeon_estimate": estimate,
        "user_query": query,
    }
    return run_case(bundle, scenario=scenario, family_mode=family_mode, claim_order=order, demo=False)


@app.post("/api/mock/{plan}/eligibility")
def mock_eligibility(plan: str, request: EligibilityRequest) -> dict[str, Any]:
    if plan not in TERMS:
        raise HTTPException(404, "Unknown mock plan")
    return external_mock_services["standard"].for_plan(plan).eligibility(request.member_token)


@app.post("/api/mock/{plan}/authorization")
def mock_authorization(plan: str, request: AuthorizationRequest, scenario: str = Query("standard")) -> dict[str, Any]:
    if plan not in TERMS:
        raise HTTPException(404, "Unknown mock plan")
    if scenario not in external_mock_services:
        raise HTTPException(422, "scenario must be standard or additional-info")
    return external_mock_services[scenario].for_plan(plan).authorization(request.claim_id, request.codes, request.missing)


@app.post("/api/mock/{plan}/claims")
def mock_claim(plan: str, request: ClaimRequest) -> dict[str, Any]:
    if plan not in TERMS:
        raise HTTPException(404, "Unknown mock plan")
    return external_mock_services["standard"].for_plan(plan).adjudicate(request.claim_id, request.amount)


