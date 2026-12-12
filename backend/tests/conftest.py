import pytest


@pytest.fixture(autouse=True)
def isolate_credentials(monkeypatch):
    # The explicit --live evaluator owns paid requests; pytest never uses a real key.
    monkeypatch.delenv('OPENROUTER_API_KEY', raising=False)
