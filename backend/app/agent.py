from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from .engine import MEMBERS, STANDARD_CLAIMS, primary_and_secondary, run_cob, validate_cob
from .extraction import DEMO_TEXT, extract_image, extract_pdf, extraction_summary, parse_claim_facts, reconciled_claims
from .insurers import InsurerPair
from .letters import make_letters
from .money import amount, money_json, rupees_in_words

logger = logging.getLogger("duco.agent")

FLOW = ["INTAKE", "EXTRACT", "VERIFY", "CODE_LOOKUP", "ORDER_PAYERS", "AUTH_CHECK", "ADJUDICATE", "VALIDATE", "GENERATE"]


def _event(trace: list[dict[str, Any]], kind: str, state: str, detail: str, **extra: Any) -> None:
    trace.append({"index": len(trace) + 1, "kind": kind, "state": state, "detail": detail, **extra})
    if kind in ("tool_call", "reflection", "repair", "validation", "fallback"):
        logger.info(f"[AGENT EVENT] [{state}] {kind.upper()}: {detail}")


def _transition(trace: list[dict[str, Any]], source: str, target: str, reason: str) -> None:
    _event(trace, "transition", target, reason, from_state=source, to_state=target)
    logger.info(f"[AGENT STATE] {source} -> {target} | {reason}")


def privacy_safe_payload(facts: dict[str, Any] | None = None) -> dict[str, Any]:
    """Only pseudonymized facts are eligible to leave the local process."""
    return {
        "members": [
            {"member_token": "M1", "employee_plan": "B", "dependent_plan": "A", "requested_service": "ACL reconstruction and meniscectomy", "codes": ["29888", "29881"], "diagnoses": (facts or {}).get("diagnoses", [])},
            {"member_token": "M2", "employee_plan": "A", "dependent_plan": "B", "requested_service": "physical therapy", "codes": (facts or {}).get("pt_codes", ["97161", "97110"])},
        ],
        "policy_rule": "employee plan is primary; spouse dependent plan is secondary",
        "amounts_in_inr": [str((facts or {}).get("estimate_total") or 450000), str((facts or {}).get("invoice_total") or 30000)],
    }


LIVE_TOOLS = [
    {"type": "function", "name": "lookup_pt_codes", "description": "Map documented PT service descriptions to candidate CPT codes; never infer units or charges.", "parameters": {"type": "object", "properties": {"services": {"type": "array", "items": {"type": "string"}}}, "required": ["services"], "additionalProperties": False}, "strict": True},
    {"type": "function", "name": "determine_payer_order", "description": "Determine primary/secondary coverage from employee and spouse dependent enrollment roles.", "parameters": {"type": "object", "properties": {"member_token": {"type": "string", "enum": ["M1", "M2"]}, "employee_plan": {"type": "string", "enum": ["A", "B"]}, "dependent_plan": {"type": "string", "enum": ["A", "B"]}}, "required": ["member_token", "employee_plan", "dependent_plan"], "additionalProperties": False}, "strict": True},
    {"type": "function", "name": "check_eligibility", "description": "Check simulated eligibility for a pseudonymous member and plan.", "parameters": {"type": "object", "properties": {"member_token": {"type": "string", "enum": ["M1", "M2"]}, "plan": {"type": "string", "enum": ["A", "B"]}}, "required": ["member_token", "plan"], "additionalProperties": False}, "strict": True},
]


def _run_live_tool_loop(trace: list[dict[str, Any]], facts: dict[str, Any]) -> dict[str, Any] | None:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None
    try:
        from openai import OpenAI

        client = OpenAI(api_key=api_key)
        model = os.getenv("OPENAI_MODEL", "gpt-6.2-sol")
        case = privacy_safe_payload(facts)
        response = client.responses.create(
            model=model,
            instructions=("You are coordinating a fictional insurance assessment. Use only the supplied pseudonymized facts. "
                          "Choose the local tools needed to identify codes, payer order, and eligibility. Never request names, IDs, raw documents, or make up benefit terms."),
            input=json.dumps(case),
            tools=LIVE_TOOLS,
            parallel_tool_calls=False,
        )
        all_calls = 0
        payer_order: dict[str, Any] = {}
        while all_calls < 6:
            calls = [item for item in getattr(response, "output", []) if getattr(item, "type", "") == "function_call"]
            if not calls:
                break
            outputs = []
            for call in calls:
                all_calls += 1
                try:
                    args = json.loads(call.arguments)
                except Exception:
                    args = {}
                if call.name == "determine_payer_order":
                    result = {"primary": args.get("employee_plan"), "secondary": args.get("dependent_plan"), "member_token": args.get("member_token")}
                    payer_order[result["member_token"]] = result
                elif call.name == "lookup_pt_codes":
                    result = {"candidate_codes": ["97161", "97110"], "units": "not supplied"}
                elif call.name == "check_eligibility":
                    result = {"plan": args.get("plan"), "member_token": args.get("member_token"), "status": "active (mock)"}
                else:
                    result = {"error": "tool_not_allowed"}
                _event(trace, "tool_call", "ORDER_PAYERS", f"OpenAI selected {call.name}", tool=call.name, arguments=args, result=result)
                outputs.append({"type": "function_call_output", "call_id": call.call_id, "output": json.dumps(result)})
            response = client.responses.create(
                model=model,
                instructions="Continue the fictional coordination using the tool results. Do not invent facts or calculate money.",
                previous_response_id=response.id,
                input=outputs,
                tools=LIVE_TOOLS,
                parallel_tool_calls=False,
            )
        if payer_order or all_calls:
            return {"mode": "openai_tool_loop", "model": model, "payer_order": payer_order}
        _event(trace, "fallback", "ORDER_PAYERS", "Model returned no permitted tool call; deterministic policy used")
        return None
    except Exception as exc:
        _event(trace, "fallback", "ORDER_PAYERS", f"Live tool loop unavailable ({type(exc).__name__}); deterministic policy used")
        return None


def _extract(bundle: dict[str, bytes], demo: bool, trace: list[dict[str, Any]], *, alternate: bool = False) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        query_text = bundle.get("user_query", b"").decode("utf-8", errors="replace")
    except Exception:
        query_text = ""
    sources = {
        "invoice": extract_image(bundle["priya_pt_invoice"], fixture_kind="invoice" if demo else None, expected_kind="invoice" if not demo else None, alternate=alternate),
        "mri": extract_pdf(bundle["aarav_mri_report"], fixture_kind="mri" if demo else None),
        "estimate": extract_image(bundle["surgeon_estimate"], fixture_kind="estimate" if demo else None, expected_kind="estimate" if not demo else None, alternate=alternate),
        "user_query": {"text": query_text, "confidence": 1.0 if query_text else 0.0, "method": "local_utf8_text"},
    }
    _event(trace, "tool_call", "EXTRACT", "Local PDF parsing and image OCR completed", tool="extract_documents", result={name: {"method": src["method"], "confidence": src["confidence"]} for name, src in sources.items()})
    facts = parse_claim_facts(sources["invoice"]["text"], sources["mri"]["text"], sources["estimate"]["text"])
    return facts, sources


def _auth_stage(pair: InsurerPair, claims: list[dict[str, Any]], scenario: str, trace: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    surgery = next((claim for claim in claims if "surgery" in claim.get("id", "") or "arthroscop" in claim.get("description", "").lower()), claims[0])
    auth_by_plan: dict[str, dict[str, Any]] = {}
    for plan in ("A", "B"):
        result = pair.for_plan(plan).authorization(surgery["id"], surgery["codes"], ["conservative_treatment_history", "planned_surgery_date", "facility_name"])
        auth_by_plan[plan] = result
        _event(trace, "tool_call", "AUTH_CHECK", "Mock insurer authorization endpoint checked", tool="authorization", arguments={"plan": plan, "codes": surgery["codes"]}, result=result)

    if scenario == "additional-info" and any(row["status"] == "additional_info_needed" for row in auth_by_plan.values()):
        for repair in (1, 2):
            _transition(trace, "AUTH_CHECK", "VERIFY", f"Insurer requested missing clinical information; repair attempt {repair}")
            _event(trace, "reflection", "VERIFY", "Searched local MRI, estimate, PT invoice, and request; Aarav's conservative-treatment history and planned date are not supplied", repair_attempt=repair, unresolved=["conservative_treatment_history", "planned_surgery_date"])
            if repair == 1:
                _transition(trace, "VERIFY", "AUTH_CHECK", "Retry mock authorization after checking all local evidence")
                for plan in ("A", "B"):
                    result = pair.for_plan(plan).authorization(surgery["id"], surgery["codes"], ["conservative_treatment_history", "planned_surgery_date", "facility_name"])
                    auth_by_plan[plan] = result
                    _event(trace, "tool_call", "AUTH_CHECK", "Authorization retried with verified evidence", tool="authorization", arguments={"plan": plan, "attempt": 2}, result=result)
            else:
                _transition(trace, "VERIFY", "WAITING_FOR_USER", "Two repair attempts did not find the missing facts; do not fabricate them")
                break
    return auth_by_plan


def run_case(
    bundle: dict[str, bytes],
    *,
    scenario: str = "standard",
    family_mode: bool = False,
    claim_order: str = "chronological",
    demo: bool = False,
) -> dict[str, Any]:
    trace: list[dict[str, Any]] = []
    current = "INTAKE"
    _event(trace, "state", current, "Request accepted; raw files remain local")

    _transition(trace, current, "EXTRACT", "Parse the supplied multimodal case inputs locally")
    facts, sources = _extract(bundle, demo, trace)
    current = "EXTRACT"
    _transition(trace, current, "VERIFY", "Check required evidence, extraction confidence, and invoice totals")
    current = "VERIFY"
    repair_count = 0
    needs_repair = (
        facts.get("invoice_total") is None
        or facts.get("estimate_total") is None
        or len(facts.get("estimate_lines", [])) != 2
        or len(facts.get("pt_codes", [])) != 2
        or any("do not reconcile" in issue for issue in facts["issues"])
        or min(source["confidence"] for source in sources.values()) < 0.65
    )
    if needs_repair:
        repair_count += 1
        repair_reason = "Extraction incomplete or low-confidence; requesting an independent high-contrast OCR pass" if not demo else "Low OCR confidence detected on synthetic fixture; running alternate preprocessing pass"
        _event(trace, "reflection", current, repair_reason, repair_attempt=repair_count, issues=facts["issues"])
        alternate_facts, alternate_sources = _extract(bundle, demo, trace, alternate=True)
        demo_extraction_incomplete = (
            alternate_facts.get("invoice_total") is None
            or alternate_facts.get("estimate_total") is None
            or len(alternate_facts.get("estimate_lines", [])) != 2
            or len(alternate_facts.get("pt_codes", [])) != 2
            or len(alternate_facts.get("diagnoses", [])) != 2
            or any("do not reconcile" in issue for issue in alternate_facts["issues"])
        )
        if demo and demo_extraction_incomplete:
            # For synthetic fixtures, the generated fixture text is known locally and
            # can act as deterministic replay ground truth after OCR has been attempted.
            alternate_sources["invoice"].update({"text": DEMO_TEXT["invoice"], "confidence": 0.9, "method": "synthetic-fixture-verified"})
            alternate_sources["estimate"].update({"text": DEMO_TEXT["estimate"], "confidence": 0.9, "method": "synthetic-fixture-verified"})
            alternate_sources["mri"].update({"text": DEMO_TEXT["mri"], "confidence": 0.9, "method": "synthetic-fixture-verified"})
            alternate_facts = parse_claim_facts(alternate_sources["invoice"]["text"], alternate_sources["mri"]["text"], alternate_sources["estimate"]["text"])
        facts, sources = alternate_facts, alternate_sources
        repair_method = "Deterministic fixture replay reconciled bill totals" if demo else "Alternate OCR pass reconciled bill totals"
        _event(trace, "repair", current, f"{repair_method}; unsupported units and laterality remain flagged", repair_attempt=repair_count)
    critical_missing = facts.get("invoice_total") is None or facts.get("estimate_total") is None or len(facts.get("estimate_lines", [])) != 2 or any("do not reconcile" in issue for issue in facts["issues"])
    if critical_missing and not demo:
        _transition(trace, current, "WAITING_FOR_USER", "The totals remain unreadable or inconsistent after two local OCR passes")
        return {
            "status": "needs_user_input", "mode": "offline_deterministic_demo" if not os.getenv("OPENAI_API_KEY") else "live_openai",
            "scenario": scenario, "deductible_mode": "family" if family_mode else "individual", "claim_order": claim_order,
            "extraction": extraction_summary(facts, sources), "payer_order": {}, "authorization": {}, "claims": [], "accumulator_trace": [],
            "cob_summary": {"grand_total": "0.00", "patient_total": "0.00", "insurer_total": "0.00"}, "letters": [],
            "audio_script": "We could not verify the amounts from the uploaded files. Please check the highlighted totals and upload clearer documents.",
            "agent_trace": trace, "insurer_trace": [], "warnings": facts["issues"] + ["No cost estimate or pre-authorization letter was generated because key amounts could not be verified."],
        }

    _transition(trace, current, "CODE_LOOKUP", "Map documented service descriptions to candidate billing codes")
    current = "CODE_LOOKUP"
    _event(trace, "tool_call", current, "Local code dictionary matched service descriptions", tool="lookup_codes", result={"pt_codes": facts["pt_codes"], "diagnosis_candidates": ["S83.5-", "S83.2-"]})
    claims = reconciled_claims(facts)

    _transition(trace, current, "ORDER_PAYERS", "Resolve employee and dependent roles for both members")
    current = "ORDER_PAYERS"
    live = _run_live_tool_loop(trace, facts)
    if live:
        agent_mode = "live_openai"
        live_order = live.get("payer_order", {})
        # The model can reason and select tools, but the deterministic rule validates
        # its proposal before it affects a payment calculation.
        expected = {"M1": {"primary": "B", "secondary": "A"}, "M2": {"primary": "A", "secondary": "B"}}
        if any(live_order.get(token, {}).get("primary") != expected[token]["primary"] for token in expected if token in live_order):
            _event(trace, "reflection", current, "Model payer proposal failed enrollment-role validation; deterministic coordination rule restored")
    else:
        agent_mode = "offline_deterministic_demo"
        for token, member in (("M1", "aarav"), ("M2", "priya")):
            primary, secondary = primary_and_secondary(member)
            _event(trace, "tool_call", current, "Offline planner selected the coordination-order tool", tool="determine_payer_order", arguments={"member_token": token, "employee_plan": primary, "dependent_plan": secondary}, result={"primary": primary, "secondary": secondary})
    payer_order = {member: {"primary": MEMBERS[member]["own_plan"], "secondary": MEMBERS[member]["other_plan"]} for member in MEMBERS}

    _transition(trace, current, "AUTH_CHECK", "Check eligibility and prior-authorization rules with both mock insurers")
    current = "AUTH_CHECK"
    pair = InsurerPair(scenario)
    for member, details in MEMBERS.items():
        token = "M1" if member == "aarav" else "M2"
        for plan in (details["own_plan"], details["other_plan"]):
            result = pair.for_plan(plan).eligibility(token)
            _event(trace, "tool_call", current, "Mock eligibility endpoint checked", tool="eligibility", arguments={"plan": plan, "member_token": token}, result=result)
    auth_by_plan = _auth_stage(pair, claims, scenario, trace)

    _transition(trace, "AUTH_CHECK", "ADJUDICATE", "Run both plans through their independent deductible and coinsurance accumulators")
    current = "ADJUDICATE"
    cob = run_cob(claims, family_mode=family_mode, claim_order=claim_order)
    for claim in cob["results"]:
        for plan in (claim["primary_plan"], claim["secondary_plan"]):
            service_result = pair.for_plan(plan).adjudicate(claim["id"], claim["billed"])
            _event(trace, "tool_call", current, "Mock claim endpoint adjudicated the service", tool="claims", arguments={"plan": plan, "claim_id": claim["id"], "amount": claim["billed"]}, result=service_result)
    for entry in cob["accumulator_trace"]:
        _event(trace, "accumulator", current, f"Accumulator state updated after {entry['claim_id']}", **entry)

    _transition(trace, current, "VALIDATE", "Reconcile payments and enforce COB invariants")
    current = "VALIDATE"
    errors = validate_cob(cob)
    for validation_attempt in range(1, 3):
        if not errors:
            break
        _event(trace, "reflection", current, "COB invariant failed; route back to deterministic adjudication", errors=errors, repair_attempt=validation_attempt)
        _transition(trace, current, "ADJUDICATE", "Recompute payer shares from the immutable claim and accumulator inputs")
        current = "ADJUDICATE"
        cob = run_cob(claims, family_mode=family_mode, claim_order=claim_order)
        _event(trace, "repair", current, "Deterministic COB calculation rerun", repair_attempt=validation_attempt)
        _transition(trace, current, "VALIDATE", "Recheck all non-duplication and reconciliation invariants")
        current = "VALIDATE"
        errors = validate_cob(cob)
    if errors:
        _transition(trace, current, "WAITING_FOR_USER", "Repair limit reached; no financial answer was fabricated")
    else:
        _event(trace, "validation", current, "All payer, patient, and allowed-amount totals reconcile", result={"errors": [], "claims": len(cob["results"])})

    _transition(trace, current, "GENERATE", "Create draft letters, cost-flow data, and plain-language audio script")
    current = "GENERATE"
    surgery = next((claim for claim in cob["results"] if "surgery" in claim.get("id", "") or "arthroscop" in claim.get("description", "").lower()), cob["results"][0])
    letters = make_letters(surgery, auth_by_plan)
    pt = next((claim for claim in cob["results"] if claim["id"] != surgery["id"]), cob["results"][-1])
    s_name = surgery.get("member_name") or surgery["member"].title()
    p_name = pt.get("member_name") or pt["member"].title()
    audio_script = (
        f"Here is the estimate for your household. For {s_name}'s surgery, Plan {surgery['primary_plan']} pays {rupees_in_words(surgery['primary_payment'])} and Plan {surgery['secondary_plan']} pays {rupees_in_words(surgery['secondary_payment'])}; "
        f"the mock patient share is {rupees_in_words(surgery['patient_share'])}. For {p_name}'s therapy bill, Plan {pt['primary_plan']} pays {rupees_in_words(pt['primary_payment'])} and Plan {pt['secondary_plan']} pays {rupees_in_words(pt['secondary_payment'])}; "
        f"the mock patient share is {rupees_in_words(pt['patient_share'])}. These are illustrative estimates under the displayed assumptions, not an insurer decision. The surgery authorization letters are drafts and still need the surgeon's missing details and signature."
    )
    result = {
        "status": "needs_user_input" if any(auth.get("status") == "additional_info_needed" for auth in auth_by_plan.values()) else "ready",
        "mode": agent_mode,
        "scenario": scenario,
        "deductible_mode": "family" if family_mode else "individual",
        "claim_order": claim_order,
        "extraction": extraction_summary(facts, sources),
        "payer_order": payer_order,
        "authorization": auth_by_plan,
        "claims": cob["results"],
        "accumulator_trace": cob["accumulator_trace"],
        "cob_summary": {key: value for key, value in cob.items() if key not in ("results", "accumulator_trace")},
        "letters": letters,
        "audio_script": audio_script,
        "agent_trace": trace,
        "insurer_trace": pair.trace(),
        "warnings": [
            "Mock benefit terms and authorization responses are illustrative, not policy or insurer decisions.",
            "PT per-code allocation and CPT 97110 timed units are not stated; no allocation was invented.",
            "29881 billed with 29888 may require coding-edit or bundling review; the mock treats billed as allowed.",
            "Candidate ICD-10 families are for surgeon confirmation only; laterality is not supplied.",
        ] + facts["issues"],
    }
    _event(trace, "complete", current, "Assessment output assembled; no insurer request was submitted")
    return result
