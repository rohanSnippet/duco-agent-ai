import app.agent as agent
from app.agent import privacy_safe_payload, run_case
from app.extraction import DEMO_TEXT, make_demo_files, parse_claim_facts


def test_minimized_openai_payload_contains_no_names_or_member_ids():
    payload = str(privacy_safe_payload())
    for secret in ("Aarav", "Priya", "Sen", "member_id", "policy_id"):
        assert secret.lower() not in payload.lower()
    assert "M1" in payload and "M2" in payload


def test_model_payer_order_is_accepted_only_after_employee_role_validation():
    trace = []
    resolved = agent._resolve_payer_order(
        {
            "M1": {"primary": "B", "secondary": "A"},
            "M2": {"primary": "B", "secondary": "A"},
        },
        trace,
    )
    assert resolved == {
        "aarav": {"primary": "B", "secondary": "A"},
        "priya": {"primary": "A", "secondary": "B"},
    }
    assert any(event["kind"] == "decision" for event in trace)
    assert any(event["kind"] == "reflection" for event in trace)


def test_validated_model_order_is_passed_into_cob_engine(monkeypatch):
    facts = parse_claim_facts(DEMO_TEXT["invoice"], DEMO_TEXT["mri"], DEMO_TEXT["estimate"])
    sources = {
        name: {"text": DEMO_TEXT[name] if name != "user_query" else DEMO_TEXT["query"], "confidence": 0.99, "method": "test"}
        for name in ("invoice", "mri", "estimate", "user_query")
    }
    proposed = {
        "M1": {"primary": "B", "secondary": "A"},
        "M2": {"primary": "A", "secondary": "B"},
    }
    monkeypatch.setattr(agent, "_extract", lambda *_args, **_kwargs: (facts, sources))
    monkeypatch.setattr(agent, "_run_live_tool_loop", lambda *_args, **_kwargs: {"mode": "openai_tool_loop", "model": "test-model", "payer_order": proposed})

    result = run_case({}, demo=False)
    claims = {claim["member"]: claim for claim in result["claims"]}
    assert result["mode"] == "live_openai"
    assert claims["aarav"]["primary_plan"] == "B"
    assert claims["priya"]["primary_plan"] == "A"
    assert result["payer_order"]["aarav"] == {"primary": "B", "secondary": "A"}


def test_invoice_and_estimate_reconcile_without_fabricated_pt_units():
    facts = parse_claim_facts(DEMO_TEXT["invoice"], DEMO_TEXT["mri"], DEMO_TEXT["estimate"])
    assert facts["invoice_total"] == 30000
    assert facts["invoice_service_date"] == "2026-10-15"
    assert facts["estimate_total"] == 450000
    assert {"CPT 97161", "CPT 97110"} == set(facts["pt_codes"])
    assert any("timed units" in issue for issue in facts["issues"])
    assert facts["laterality"] == "unspecified"


def test_standard_demo_has_a_repair_validation_and_private_tool_trace():
    result = run_case(make_demo_files(), demo=True)
    assert result["mode"] == "offline_deterministic_demo"
    assert any(event["kind"] == "repair" for event in result["agent_trace"])
    assert any(event["kind"] == "validation" for event in result["agent_trace"])
    tool_events = [event for event in result["agent_trace"] if event["kind"] == "tool_call"]
    assert tool_events
    assert "Aarav" not in str(tool_events)
    assert "Priya" not in str(tool_events)


def test_additional_information_scenario_replans_and_stops_for_missing_facts():
    result = run_case(make_demo_files(), demo=True, scenario="additional-info")
    assert result["authorization"]["A"]["status"] == "additional_info_needed"
    assert result["authorization"]["B"]["status"] == "required_draft_ready"
    assert any(event["state"] == "WAITING_FOR_USER" for event in result["agent_trace"])
    assert [event["repair_attempt"] for event in result["agent_trace"] if event.get("repair_attempt")] == [1, 1, 1, 2]
    assert all(letter["submission_status"] == "not_submitted" for letter in result["letters"])


def test_draft_letters_disclose_payer_roles_and_keep_missing_fields_as_placeholders():
    result = run_case(make_demo_files(), demo=True)
    plan_a, plan_b = result["letters"]
    assert "secondary insurer" in plan_a["body"]
    assert "primary insurer" in plan_b["body"]
    for letter in result["letters"]:
        assert "[Member ID]" in letter["body"]
        assert "[Policy ID]" in letter["body"]
        assert "[Planned surgery date]" in letter["body"]
        assert "[Facility name and address]" in letter["body"]
        assert "[Treating surgeon signature]" in letter["body"]
        assert "not been submitted" in letter["body"]


def test_invariant_failure_routes_back_through_adjudication(monkeypatch):
    original = agent.run_cob
    calls = 0

    def first_result_corrupt(*args, **kwargs):
        nonlocal calls
        calls += 1
        result = original(*args, **kwargs)
        if calls == 1:
            result["results"][0]["patient_share"] = "1.00"
        return result

    monkeypatch.setattr(agent, "run_cob", first_result_corrupt)
    result = run_case(make_demo_files(), demo=True)
    assert any(event.get("from_state") == "VALIDATE" and event.get("to_state") == "ADJUDICATE" for event in result["agent_trace"])
    assert any(event["kind"] == "repair" and event["state"] == "ADJUDICATE" for event in result["agent_trace"])
    assert result["claims"][0]["patient_share"] in {"0.00", "4000.00"}
