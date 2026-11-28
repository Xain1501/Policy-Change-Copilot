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


# ---------------------------------------------------------------- v5: final-answer number guard
from copilot.agent import template_answer, ungrounded_numbers  # noqa: E402
from copilot.tools import compute_bounds as tool_compute_bounds  # noqa: E402

H04_CALLS = [call("compute_bounds", {"scenario_id": "S02", "observation_set": "sparse"}, "a"),
             call("compute_bounds", {"scenario_id": "S11", "observation_set": "sparse"}, "b")]
H04_ROUNDED = ("S02: 3 to 178, S11: 2 to 176. Both upper bounds are around 17-18 % of the 1,000 requests.")
H04_GOOD = "S02: 3 to 178 (17.8 %), S11: 2 to 176 (17.6 %) of 1,000 requests."


def test_ungrounded_numbers_h04_rounding():
    trace = [{"name": "compute_bounds", "result": tool_compute_bounds(scenario_id=s, observation_set="sparse")}
             for s in ("S02", "S11")]
    assert ungrounded_numbers(H04_ROUNDED, trace) == ["17", "18"]
    assert ungrounded_numbers(H04_GOOD, trace) == []
    assert ungrounded_numbers("Step 2 of 3 for S02.", trace) == []          # IDs and small ints exempt


def test_guard_retry_fixes_h04(tmp_path):
    llm = FakeLLM(H04_CALLS + [{"text": H04_ROUNDED}, {"text": H04_GOOD}])
    res = Agent(llm, trace_dir=tmp_path).run("Compare the impact of S02 and S11 on the sparse logs.")
    assert res.final_text == H04_GOOD and res.guard_triggered and res.guard_fallback is None
    assert res.guard_ungrounded == ["17", "18"]
    assert "17, 18" in llm.requests[-1]["messages"][-1]["content"]          # model told which numbers
    assert all(m.get("content") != H04_ROUNDED for m in res.history)       # rejected draft not kept
    trace_file = next(tmp_path.iterdir())
    rec = json.loads(trace_file.read_text(encoding="utf-8").splitlines()[0])
    assert rec["guard_triggered"] is True and rec["guard_ungrounded"] == ["17", "18"]


def test_guard_falls_back_to_explain_text(tmp_path, monkeypatch):
    import copilot.explain
    class ExplainLLM:
        def chat(self, messages, tools=None, system=None):
            return {"text": "Between 2 and 196 of 1000 requests could change.", "tool_calls": []}
    monkeypatch.setattr(copilot.explain, "_default_llm", lambda: ExplainLLM())
    args = {"scenario_id": "S01", "observation_set": "sparse"}
    bounds = tool_compute_bounds(**args)
    llm = FakeLLM([call("compute_bounds", args, "a"),
                   call("explain_result", {"result_json": bounds}, "b"),
                   {"text": "About 150 requests."}, {"text": "Roughly 160."}])
    res = Agent(llm, trace_dir=tmp_path).run("How many in S01 sparse?")
    assert res.guard_triggered and res.guard_fallback == "explain_result"
    assert res.final_text == "Between 2 and 196 of 1000 requests could change."


def test_guard_falls_back_to_template_and_no_tool_case(tmp_path):
    # v1-Q20 style: no tool called, invented numbers, retry still invents -> template
    llm = FakeLLM([{"text": "Lower 123, upper 456."}, {"text": "Fine: 123 to 456."}])
    res = Agent(llm, trace_dir=tmp_path).run("Just guess S01.")
    assert res.guard_triggered and res.guard_fallback == "template"
    assert "only report numbers computed by the analysis tools" in res.final_text
    # with a real tool result the template is built from it and is itself grounded
    llm = FakeLLM([H04_CALLS[0], {"text": "About 99 requests."}, {"text": "About 98."}])
    res = Agent(llm, trace_dir=tmp_path).run("S02 sparse?")
    assert res.guard_fallback == "template" and "Between 3 and 178 of 1000" in res.final_text
    assert ungrounded_numbers(res.final_text, res.tool_trace) == []


def test_guard_not_triggered_for_grounded_answer(tmp_path):
    llm = FakeLLM([call("compute_bounds", {"scenario_id": "S10", "observation_set": "sparse"}),
                   {"text": "Between 21 and 361 of 1000 requests (2.1 % to 36.1 %)."}])
    res = Agent(llm, trace_dir=tmp_path).run("S10 sparse?")
    assert not res.guard_triggered and res.steps == 2 and len(llm.requests) == 2


def test_template_answer_covers_tool_types():
    from copilot.tools import diff_rules, demo_walkthrough, list_datasets
    text = template_answer([{"name": "diff_rules", "result": diff_rules(scenario_id="S01")},
                            {"name": "list_datasets", "result": list_datasets()},
                            {"name": "demo_walkthrough", "result": demo_walkthrough()}])
    assert "/ledger/public/*" in text and "S14" in text and "194 -> 48 -> 0" in text
