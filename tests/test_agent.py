"""Phase 6 tests: the agent loop with a scripted fake LLM (no API calls)."""
import json

import pytest

from copilot.agent import MAX_TOOL_RESULT_CHARS, PROMPT_VERSION, Agent, _tool_message_content
from copilot.llm import LLMError
from copilot.tools import TOOLS


class FakeLLM:
    """Returns pre-scripted responses and records every request it receives."""
    model = "fake"

    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def chat(self, messages, tools=None, system=None):
        self.requests.append({"messages": [dict(m) for m in messages], "tools": tools, "system": system})
        nxt = self.responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return {"text": nxt.get("text", ""), "tool_calls": nxt.get("tool_calls", []),
                "usage": {"input_tokens": 10, "output_tokens": 5}}


def call(name, args, cid="c1"):
    return {"tool_calls": [{"id": cid, "name": name, "arguments": args}]}


def test_tool_call_then_answer(tmp_path):
    llm = FakeLLM([call("diff_rules", {"scenario_id": "S01"}), {"text": "Paths were narrowed."}])
    res = Agent(llm, trace_dir=tmp_path).run("What changed in S01?")
    assert res.final_text == "Paths were narrowed." and res.steps == 2
    assert [(t["name"], t["status"]) for t in res.tool_trace] == [("diff_rules", "SUCCESS")]
    tool_msg = llm.requests[1]["messages"][-1]
    assert tool_msg["role"] == "tool" and json.loads(tool_msg["content"])["semantic_equal"] is False
    assert llm.requests[0]["system"].startswith("You are Policy Change Copilot")
    assert {t["name"] for t in llm.requests[0]["tools"]} == set(TOOLS)
    assert res.usage == {"input_tokens": 20, "output_tokens": 10, "retries": 0, "retry_wait_s": 0, "tool_llm_calls": 0}, res.usage


def test_multi_tool_sequence_and_history(tmp_path):
    llm = FakeLLM([
        call("diff_rules", {"scenario_id": "S10"}, "a"),
        call("compute_bounds", {"scenario_id": "S10", "observation_set": "sparse"}, "b"),
        {"text": "Between 21 and 361 requests."},
        {"text": "Follow-up answer."},
    ])
    agent = Agent(llm, trace_dir=tmp_path)
    first = agent.run("Is S10 risky on sparse logs?")
    assert [t["name"] for t in first.tool_trace] == ["diff_rules", "compute_bounds"]
    assert first.tool_trace[1]["result"]["lower"] == 21
    second = agent.run("And in one sentence?", history=first.history)
    assert second.final_text == "Follow-up answer."
    sent = llm.requests[-1]["messages"]
    assert sent[0]["content"] == "Is S10 risky on sparse logs?" and sent[-1]["content"] == "And in one sentence?"


def test_tool_errors_are_returned_to_the_model(tmp_path):
    llm = FakeLLM([call("compute_bounds", {"scenario_id": "S99", "observation_set": "partial"}),
                   call("no_such_tool", {}), {"text": "S99 does not exist."}])
    res = Agent(llm, trace_dir=tmp_path).run("Analyse S99")
    assert [t["status"] for t in res.tool_trace] == ["ERROR", "ERROR"]
    assert "unknown tool" in res.tool_trace[1]["result"]["message"]


def test_max_steps_stops_with_clear_message(tmp_path):
    llm = FakeLLM([call("list_datasets", {}, f"c{i}") for i in range(3)])
    res = Agent(llm, max_steps=3, trace_dir=tmp_path).run("loop forever")
    assert "could not finish" in res.final_text and res.steps == 3 and len(res.tool_trace) == 3


def test_llm_error_is_handled(tmp_path):
    res = Agent(FakeLLM([LLMError("authentication failed")]), trace_dir=tmp_path).run("hi")
    assert "could not be reached" in res.final_text and res.error and res.steps == 0


def test_truncation_flag():
    big = {"status": "SUCCESS", "blob": "x" * (MAX_TOOL_RESULT_CHARS * 2)}
    out = _tool_message_content(big)
    assert len(out) <= MAX_TOOL_RESULT_CHARS + 100
    parsed = json.loads(out)
    assert parsed["truncated"] is True and parsed["status"] == "SUCCESS"
    assert _tool_message_content({"status": "SUCCESS"}) == '{"status": "SUCCESS"}'


def test_trace_file_written(tmp_path):
    agent = Agent(FakeLLM([call("list_datasets", {}), {"text": "S01..S14"}]), trace_dir=tmp_path)
    agent.run("Which scenarios?")
    lines = agent.trace_path.read_text(encoding="utf-8").splitlines()
    rec = json.loads(lines[0])
    assert rec["prompt_version"] == PROMPT_VERSION and rec["user_message"] == "Which scenarios?"
    assert rec["tool_calls"] == [{"step": 1, "name": "list_datasets", "arguments": {}, "status": "SUCCESS"}]
    assert rec["final_text"] == "S01..S14" and "latency_s" in rec


@pytest.mark.llm
def test_live_agent_s01_diff(tmp_path):
    """Phase 6 acceptance with the real model. Run with: pytest -m llm"""
    from copilot.agent import build_agent
    res = build_agent(trace_dir=tmp_path).run("What changed between the old and new policy in S01?")
    assert "diff_rules" in [t["name"] for t in res.tool_trace]
    assert "/ledger/public/*" in res.final_text


def test_llm_usage_inside_tools_is_counted_and_stripped(tmp_path):
    """explain_result's own LLM call must count in the totals but never reach the model or the trace."""
    def tool_with_inner_llm():
        return {"status": "SUCCESS", "text": "ok",
                "_usage": {"llm_calls": 1, "input_tokens": 700, "output_tokens": 70, "retries": 0, "retry_wait_s": 0}}
    tools = {"inner": (tool_with_inner_llm, {"name": "inner", "description": "d", "parameters": {"type": "object", "properties": {}}})}
    llm = FakeLLM([call("inner", {}), {"text": "done"}])
    agent = Agent(llm, tools=tools, trace_dir=tmp_path)
    res = agent.run("go")
    assert res.usage["tool_llm_calls"] == 1
    assert res.usage["input_tokens"] == 20 + 700 and res.usage["output_tokens"] == 10 + 70
    assert "_usage" not in res.tool_trace[0]["result"]                    # not in the trace
    assert "_usage" not in llm.requests[1]["messages"][-1]["content"]     # not sent to the model
    rec = json.loads(agent.trace_path.read_text(encoding="utf-8").splitlines()[0])
    assert rec["total_llm_calls"] == 3                                    # 2 agent calls + 1 inside the tool
