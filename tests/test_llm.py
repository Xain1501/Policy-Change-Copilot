"""Phase 4 tests for the LLM adapter. Offline (fake SDK clients); the real call is marked `llm`."""
import json
from types import SimpleNamespace as NS

import httpx2 as httpx  # HTTP library bundled with the openai SDK
import openai
import pytest

import copilot.llm as llm_mod
from copilot.llm import ECHO_TOOL, LLMClient, LLMError, tool_result_message


@pytest.fixture
def env(monkeypatch, tmp_path):
    """Isolate from the real .env: point at an empty file and set variables explicitly."""
    for k in ("LLM_PROVIDER", "LLM_MODEL", "OPENAI_API_KEY", "OPENAI_BASE_URL", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    empty = tmp_path / ".env"
    empty.write_text("", encoding="utf-8")

    def set_env(**variables):
        """Set the given environment variables and return the (empty) .env path to use."""
        for key, value in variables.items():
            monkeypatch.setenv(key, value)
        return empty

    return set_env


def test_config_errors(env):
    f = env(LLM_PROVIDER="openai_compat", LLM_MODEL="m")
    with pytest.raises(LLMError, match="OPENAI_API_KEY"):
        LLMClient(env_file=f)
    f = env(LLM_PROVIDER="bogus", LLM_MODEL="m")
    with pytest.raises(LLMError, match="unknown LLM_PROVIDER"):
        LLMClient(env_file=f)


CONVO = [
    {"role": "user", "content": "echo hi"},
    {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "name": "echo", "arguments": {"text": "hi"}}]},
    tool_result_message("c1", "echo", '{"echo": "hi"}'),
]


def test_openai_format(env):
    client = LLMClient(env_file=env(LLM_PROVIDER="openai_compat", LLM_MODEL="m", OPENAI_API_KEY="k"))
    seen = {}

    def create(**kw):
        seen.update(kw)
        msg = NS(content=None, tool_calls=[NS(id="c2", function=NS(name="echo", arguments='{"text": "x"}'))])
        return NS(choices=[NS(message=msg)], usage=NS(prompt_tokens=5, completion_tokens=2))

    client._client = NS(chat=NS(completions=NS(create=create)))
    out = client.chat(CONVO, tools=[ECHO_TOOL], system="SYS")
    assert seen["messages"][0] == {"role": "system", "content": "SYS"}
    assert seen["messages"][2]["tool_calls"][0]["function"] == {"name": "echo", "arguments": '{"text": "hi"}'}
    assert seen["messages"][3] == {"role": "tool", "tool_call_id": "c1", "content": '{"echo": "hi"}'}
    assert seen["tools"][0]["function"]["parameters"] == ECHO_TOOL["parameters"]
    assert out["tool_calls"] == [{"id": "c2", "name": "echo", "arguments": {"text": "x"}}]


def test_anthropic_format(env):
    client = LLMClient(env_file=env(LLM_PROVIDER="anthropic", LLM_MODEL="m", ANTHROPIC_API_KEY="k"))
    seen = {}

    def create(**kw):
        seen.update(kw)
        content = [NS(type="text", text="done"), NS(type="tool_use", id="t9", name="echo", input={"text": "y"})]
        return NS(content=content, usage=NS(input_tokens=3, output_tokens=1))

    client._client = NS(messages=NS(create=create))
    out = client.chat(CONVO, tools=[ECHO_TOOL], system="SYS")
    assert seen["system"] == "SYS" and seen["tools"][0]["input_schema"] == ECHO_TOOL["parameters"]
    assert seen["messages"][1]["content"][0] == {"type": "tool_use", "id": "c1", "name": "echo", "input": {"text": "hi"}}
    assert seen["messages"][2] == {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "c1", "content": '{"echo": "hi"}'}]}
    assert out["text"] == "done" and out["tool_calls"][0]["arguments"] == {"text": "y"}


def _rate_limit():
    resp = httpx.Response(429, request=httpx.Request("POST", "http://x"), headers={"retry-after": "0"})
    return openai.RateLimitError("slow down", response=resp, body={"error": {"message": "rate limited"}})


def test_retry_then_success_and_give_up(env, monkeypatch):
    monkeypatch.setattr(llm_mod.time, "sleep", lambda s: None)
    monkeypatch.setattr(llm_mod.LLMClient, "_backoff", staticmethod(lambda a, e: 0))
    client = LLMClient(env_file=env(LLM_PROVIDER="openai_compat", LLM_MODEL="m", OPENAI_API_KEY="k"))
    calls = {"n": 0}

    def flaky(**kw):
        calls["n"] += 1
        if calls["n"] < 3:
            raise _rate_limit()
        return NS(choices=[NS(message=NS(content="ok", tool_calls=None))], usage=None)

    client._client = NS(chat=NS(completions=NS(create=flaky)))
    out = client.chat([{"role": "user", "content": "hi"}])
    assert out["text"] == "ok" and calls["n"] == 3 and out["usage"]["retries"] == 2

    def always(**kw):
        raise _rate_limit()

    client._client = NS(chat=NS(completions=NS(create=always)))
    with pytest.raises(LLMError, match="gave up after 3 retries"):
        client.chat([{"role": "user", "content": "hi"}])


@pytest.mark.llm
def test_real_provider_smoke():
    """Real API call (costs a little quota). Run with: pytest -m llm"""
    client = LLMClient()
    out = client.chat([{"role": "user", "content": "Reply with the single word OK"}])
    assert "ok" in out["text"].lower()
    json.dumps(out["usage"])


def _tool_use_failed():
    resp = httpx.Response(400, request=httpx.Request("POST", "http://x"))
    body = {"error": {"message": "Failed to parse tool call arguments as JSON", "code": "tool_use_failed"}}
    return openai.BadRequestError("bad tool call", response=resp, body=body)


def test_malformed_tool_call_retried_with_higher_temperature(env):
    client = LLMClient(env_file=env(LLM_PROVIDER="openai_compat", LLM_MODEL="m", OPENAI_API_KEY="k"))
    temps = []

    def create(**kw):
        temps.append(kw["temperature"])
        if len(temps) == 1:
            raise _tool_use_failed()
        return NS(choices=[NS(message=NS(content="ok", tool_calls=None))], usage=None)

    client._client = NS(chat=NS(completions=NS(create=create)))
    out = client.chat([{"role": "user", "content": "hi"}])
    assert out["text"] == "ok" and temps == [0.0, 0.6] and out["usage"]["bad_tool_call_retries"] == 1


def test_malformed_tool_call_gives_up(env):
    client = LLMClient(env_file=env(LLM_PROVIDER="openai_compat", LLM_MODEL="m", OPENAI_API_KEY="k"))

    def always(**kw):
        raise _tool_use_failed()

    client._client = NS(chat=NS(completions=NS(create=always)))
    with pytest.raises(LLMError, match="invalid tool calls"):
        client.chat([{"role": "user", "content": "hi"}])


def test_other_400_is_not_retried(env):
    client = LLMClient(env_file=env(LLM_PROVIDER="openai_compat", LLM_MODEL="m", OPENAI_API_KEY="k"))
    calls = []

    def bad(**kw):
        calls.append(1)
        resp = httpx.Response(400, request=httpx.Request("POST", "http://x"))
        raise openai.BadRequestError("bad", response=resp, body={"error": {"message": "context too long"}})

    client._client = NS(chat=NS(completions=NS(create=bad)))
    with pytest.raises(LLMError, match="context too long"):
        client.chat([{"role": "user", "content": "hi"}])
    assert len(calls) == 1
