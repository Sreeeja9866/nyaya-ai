from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from nyaya.llm.provider import ClaudeLLM, LLMError, LLMNotConfigured, LLMRefused, _load_env_file


class Out(BaseModel):
    answer: str


def stub_client(stop_reason="end_turn", parsed=None, raises=None):
    calls = []

    def parse(**kwargs):
        calls.append(kwargs)
        if raises:
            raise raises
        return SimpleNamespace(stop_reason=stop_reason, parsed_output=parsed,
                               model="claude-opus-5-5",
                               usage=SimpleNamespace(input_tokens=1200, output_tokens=300))

    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=parse)))
    return client, calls


def test_success_and_request_shape():
    client, calls = stub_client(parsed=Out(answer="ok"))
    out = ClaudeLLM(client=client).structured(system="s", user="u", output=Out)
    assert out.answer == "ok"
    kw = calls[0]
    assert kw["model"] == "claude-opus-5-5"
    assert kw["output_format"] is Out
    assert kw["output_config"] == {"effort": "medium"}
    assert kw["fallbacks"] == "default"
    assert kw["betas"] == ["server-side-fallback-2026-07-01"]
    assert kw["messages"] == [{"role": "user", "content": "u"}]


def test_usage_recorded_without_content():
    client, _ = stub_client(parsed=Out(answer="ok"))
    llm = ClaudeLLM(client=client)
    llm.structured(system="s", user="u", output=Out)
    assert llm.usage == [{"model": "claude-opus-5-5", "input": 1200, "output": 300,
                          "cache_read": 0}]


def test_refusal():
    client, _ = stub_client(stop_reason="refusal")
    with pytest.raises(LLMRefused):
        ClaudeLLM(client=client).structured(system="s", user="u", output=Out)


def test_truncated():
    client, _ = stub_client(stop_reason="max_tokens", parsed=Out(answer="x"))
    with pytest.raises(LLMError, match="cut off"):
        ClaudeLLM(client=client).structured(system="s", user="u", output=Out)


def test_missing_credentials_is_not_configured():
    client, _ = stub_client(raises=TypeError("Could not resolve authentication method."))
    with pytest.raises(LLMNotConfigured):
        ClaudeLLM(client=client).structured(system="s", user="u", output=Out)


def test_other_type_errors_are_not_swallowed():
    client, _ = stub_client(raises=TypeError("something else"))
    with pytest.raises(TypeError):
        ClaudeLLM(client=client).structured(system="s", user="u", output=Out)


def test_env_file_reads_only_anthropic_keys(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OTHER", raising=False)
    f = tmp_path / ".env"
    f.write_text('ANTHROPIC_API_KEY="test-key"\nOTHER=1\n# comment\n', encoding="utf-8")
    _load_env_file(f)
    import os

    assert os.environ["ANTHROPIC_API_KEY"] == "test-key"
    assert "OTHER" not in os.environ
    monkeypatch.delenv("ANTHROPIC_API_KEY")
