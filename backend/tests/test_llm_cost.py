import anthropic

from nyaya.llm import ClaudeLLM
from nyaya.llm.provider import MAX_RETRIES, TIMEOUT_S, cost_usd


def test_cost_at_list_price():
    usage = [{"model": "claude-opus-5-5", "input": 10_000, "output": 2_000, "cache_read": 0},
             {"model": "claude-opus-5-5", "input": 1_000, "output": 500, "cache_read": 50_000}]
    # (11,000 x 4 + 2,500 x 20 + 50,000 x 0.4) / 1e6
    assert cost_usd(usage) == 0.114


def test_client_has_a_timeout_and_retries(monkeypatch):
    made = {}

    class Spy(anthropic.Anthropic):
        def __init__(self, **kw):
            made.update(kw)
            raise RuntimeError("stop before any request")

    monkeypatch.setattr(anthropic, "Anthropic", Spy)
    try:
        ClaudeLLM().structured(system="s", user="u", output=None)
    except RuntimeError:
        pass
    assert made == {"timeout": TIMEOUT_S, "max_retries": MAX_RETRIES}
    assert TIMEOUT_S < 300  # under Cloud Run's request limit
