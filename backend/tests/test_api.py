from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_health_and_demo_api():
    assert client.get("/api/health").json()["status"] == "ok"
    response = client.post("/api/analyze/demo?scenario=standard")
    assert response.status_code == 200
    payload = response.json()
    assert payload["cob_summary"]["patient_total"] == "4000.00"
    assert len(payload["letters"]) == 2


def test_mock_insurer_endpoints_are_separate_and_stateful():
    first = client.post("/api/mock/A/claims", json={"claim_id": "test-idempotency", "amount": "100.00"})
    second = client.post("/api/mock/A/claims", json={"claim_id": "test-idempotency", "amount": "100.00"})
    assert first.json()["status"] == "simulated_processed"
    assert second.json()["status"] == "duplicate_rejected"
