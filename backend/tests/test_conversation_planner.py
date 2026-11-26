import asyncio
import json

from app import planner
from app.intake import Workspace, conversation


def test_live_planner_drives_real_clarification_and_keeps_claims_separate(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    requests = []

    async def scripted(provider, key, model, snapshot, actions):
        requests.append(json.dumps([snapshot, actions]))
        return "ask_secondary" if "ask_secondary" in actions else next(iter(actions))

    monkeypatch.setattr(planner, "choose", scripted)

    async def run():
        first = await conversation(Workspace(), "", "Claim: Alice MRI\nWho pays first?\nClaim: Ben PT\nDraft a letter", [])
        assert first["planner"] == "Live Groq"
        assert first["context"]["claims"]["Alice MRI"]["pending"] == "secondary"
        assert first["context"]["claims"]["Ben PT"]["pending"] == "service"
        second = await conversation(Workspace.model_validate(first["context"]), "Alice MRI", "Private Insurer", [])
        assert second["context"]["claims"]["Alice MRI"]["facts"]["secondary"] == "Private Insurer"
        assert second["context"]["claims"]["Ben PT"]["facts"] == {}
        third = await conversation(Workspace.model_validate(second["context"]), "Alice MRI", "Other Insurer", [])
        assert third["status"] == "resolved"
        assert "Private Insurer" in third["message"]
        assert third["trace"][-1]["tool"] == "order"
        for secret in ("Alice", "Ben", "Private Insurer", "Other Insurer"):
            assert secret not in str(requests)
    asyncio.run(run())


def test_failure_is_visible_and_uses_local_result(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    async def unavailable(*args):
        raise ValueError("private response text")
    monkeypatch.setattr(planner, "choose", unavailable)
    result = asyncio.run(conversation(Workspace(), "", "Who pays first?\nPrimary: North\nSecondary: East", []))
    assert result["status"] == "resolved"
    assert result["planner"] == "Deterministic planner"
    assert "Continued locally" in result["planner_notice"]
    assert "private response" not in result["planner_notice"]


def test_narrative_segment_preserves_first_claim(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "offline")
    result = asyncio.run(conversation(Workspace(), "", "Who pays first for my bill? And my wife needs an authorization letter.", []))
    assert len(result["context"]["claims"]) == 2
    assert result["context"]["claims"]["Claim 1"]["goals"] == ["order"]
    assert result["context"]["claims"]["Claim 2"]["goals"] == ["letter"]

def test_real_sdk_roundtrip_validates_tool_and_model(monkeypatch):
    import httpx
    from openai import AsyncOpenAI as Client

    def handle(request):
        data = json.loads(request.content)
        assert data["model"] == "fixture-model"
        return httpx.Response(200, json={
            "id": "response-test", "object": "chat.completion", "created": 1, "model": data["model"],
            "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {"role": "assistant",
                "tool_calls": [{"id": "call-test", "type": "function", "function": {
                    "name": data["tools"][0]["function"]["name"], "arguments": "{}"}}]}}]})

    def client(**kwargs):
        return Client(**kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle)))

    monkeypatch.setattr(planner, "AsyncOpenAI", client)
    result = asyncio.run(planner.choose("groq", "fake", "fixture-model", {"claim": "C1"}, {"order": "Check payer order"}))
    assert result == "order"

def test_household_summary_preserves_unresolved_claim(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "offline")
    first = asyncio.run(conversation(Workspace(), "", "Claim: Therapy\nWho pays first?\nPrimary: A\nSecondary: B\nClaim: Surgery\nDraft a letter", []))
    summary = asyncio.run(conversation(Workspace.model_validate(first["context"]), "", "Summarize both claims", []))
    assert summary["status"] == "clarify"
    assert "Primary: A" in summary["message"]
    assert "What service" in summary["message"]
    assert summary["context"]["claims"] == first["context"]["claims"]
