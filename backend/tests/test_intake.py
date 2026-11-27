import asyncio

import httpx

from app.main import app


def test_question_then_document_then_answer_finishes_without_medical_files():
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            async def send(data, files=None):
                response = await client.post("/api/analyze", data=data, files=files)
                assert response.status_code == 200
                return response.json()

            import json
            first = await send({"user_query": "Which insurer pays first?"})
            assert first["status"] == "clarify"
            assert first["context"]["pending"] == "primary"
            second = await send({"context": json.dumps(first["context"])},
                                {"files": ("card.txt", b"Employee plan: Maple Mutual")})
            assert second["context"]["pending"] == "secondary"
            third = await send({"context": json.dumps(second["context"]), "user_query": "Cedar Health"})
            assert third["status"] == "resolved"
            assert "Primary: Maple Mutual" in third["message"]
            assert "Secondary: Cedar Health" in third["message"]
    asyncio.run(run())


def test_financial_inputs_only_and_no_premature_estimate():
    from app.intake import advance, Context
    ctx = Context()
    first = advance(ctx, "How much will I owe?\nPrimary: Blue\nSecondary: Green", ["Invoice total: 8,000"])
    assert first["status"] == "clarify"
    assert "8,000" in first["message"]
    assert advance(ctx, "8000", [])["context"]["pending"] == "primary_terms"
    assert advance(ctx, "1000; 20%; 5000", [])["context"]["pending"] == "secondary_terms"
    assert advance(ctx, "unknown", [])["status"] == "clarify"
    final = advance(ctx, "2000; 10%; 5000", [])
    assert final["status"] == "resolved"
    assert "Primary pays ₹5,600.00" in final["message"]
    assert "Secondary pays ₹2,400.00" in final["message"]


def test_letter_only_skips_financial_questions():
    from app.intake import advance, Context
    assert advance(Context(), "Draft a pre-auth letter", [])["context"]["pending"] == "service"
