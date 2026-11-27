import pytest


@pytest.fixture(autouse=True)
def offline_by_default(monkeypatch):
    """Developer credentials must never turn regression tests into billable calls."""
    monkeypatch.setenv("LLM_PROVIDER", "offline")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEY", "")
