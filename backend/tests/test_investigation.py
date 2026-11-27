import json
from decimal import Decimal

from fastapi.testclient import TestClient

from app import investigation as agent
from app.households import sample
from app.main import app

client = TestClient(app)


def test_payment_allocated_across_bills():
    payment = agent.PostedPayment(source="Insurer", gross_payment_rupees="8500.50",
                                  portion_for_other_bills_rupees="500.25")
    ledger = agent.Ledger(billed_rupees="12000", payments=[payment])
    evidence = {Decimal("12000"), Decimal("8500.50"), Decimal("500.25")}
    result = ledger.reconcile(evidence)
    assert result.payments[0].amount_paise == 800025
    assert result.bill_paise - result.payments[0].amount_paise == 399975
    assert ledger.reconcile(evidence - {Decimal("500.25")}) is None
    payment.portion_for_other_bills_rupees = "12000"
    assert ledger.reconcile(evidence) is None


def script(monkeypatch, *decisions):
    seen = []
    sequence = iter(decisions)

    async def model(case):
        seen.append(json.loads(json.dumps(case)))
        return agent.Decision.model_validate({"decision": next(sequence)}).decision

    monkeypatch.setattr(agent, "decide", model)
    return seen


def respond(*cards):
    return {"action": "respond", "components": list(cards)}


def send(message="", context=None, files=None, selection=None):
    return client.post("/api/investigate", data={
        "user_query": message, "context": json.dumps(context or {}),
        "interaction": json.dumps(selection or {})}, files=files)


def test_receipts_duplicate_conflict_and_correction(monkeypatch):
    upload = {"type":"document_upload","title":"Check the settlement","content":"The bill mentions a payment.",
              "documents":["Settlement statement"]}
    seen = script(monkeypatch, respond(upload),
                  {"action":"read_document","document_id":"missing","offset":0},
                  {"action":"reconcile","bill_paise":120000,"payments":[{"source":"Plan paid","amount_paise":130000}]},
                  respond({"type":"financial_breakdown","tool_id":"tool-2"}),
                  {"action":"reconcile","bill_paise":120000,"payments":[{"source":"Corrected payment","amount_paise":100000}]},
                  respond({"type":"financial_breakdown","tool_id":"tool-1"}))
    start = send("My clinic billed 1200 rupees. They mention a payment.").json()
    files = [("files",("settlement.txt",b"Paid INR 1300")),("files",("copy.txt",b"Paid INR 1300"))]
    mid = send(context=start["context"], files=files, selection={"values":["Settlement statement"]}).json()
    assert len(mid["context"]["documents"]) == 1
    assert seen[1]["user"]["attachments"][1]["duplicate"]
    assert "error" in seen[2]["tools"]["tool-1"]
    assert mid["components"][0]["rows"][-1] == {"label":"Excess payments","value":"INR 100.00"}
    end = send("Correction: they paid 1000", mid["context"]).json()
    assert len(end["context"]["history"]) == 3
    assert end["components"][0]["rows"][-1]["value"] == "INR 200.00"


def test_supported_two_policy_case_and_invalid_reference_repair(monkeypatch):
    case = sample()
    script(monkeypatch, respond({"type":"cob_result","tool_id":"invalid"}),
           {"action":"coordinate","request":{"case":case}}, respond({"type":"cob_result","tool_id":"tool-2"}))
    result = send(json.dumps(case)).json()
    assert result["trace"] == ["verification needed","coordinate"]
    assert len(result["components"][0]["rows"]) == 3 * len(case["claims"])


def test_single_policy_with_evidence_supplied_up_front(monkeypatch):
    case = sample()
    case["policies"] = case["policies"][:1]
    case["claims"] = case["claims"][:1]
    script(monkeypatch, {"action":"estimate_single","request":{"case":case}},
           respond({"type":"financial_breakdown","tool_id":"tool-1"}))
    result = send(json.dumps(case)).json()
    assert result["trace"] == ["estimate_single"]
    assert result["components"][0]["rows"][0]["label"] == "Allowed"


def test_invalid_model_responses_are_bounded(monkeypatch):
    script(monkeypatch, *[respond({"type":"html","content":"bad"})]*8)
    response = send("What is outstanding?")
    assert response.status_code == 422
    assert "html" not in response.text



def test_retrieve_earlier_evidence_in_long_case(monkeypatch):
    history = [{"user":{"message":f"Statement {i}", "interaction":{"values":["Clinic"]}},
                "assistant":[{"type":"text","title":"Note","content":"Verified settlement"}],
                "tools":{"results":{"entry":"old receipt"}}} for i in range(35)]
    seen = script(monkeypatch, {"action":"read_turn","turn":1,"offset":0}, respond(
        {"type":"claim_summary","title":"Prior evidence","rows":[{"label":"Receipt","value":"Verified settlement"}]},
        {"type":"confirmation","title":"Is this the same visit?","options":["Same visit","Different visit"],"allow_custom":True}))
    response = send("Check the earlier receipt", {"history":history, "documents":[]}).json()
    assert "old receipt" in seen[1]["tools"]["tool-1"]["excerpt"]
    assert len(response["components"]) == 2
    assert response["context"]["history"][-1]["tools"]["calls"][0]["turn"] == 1
