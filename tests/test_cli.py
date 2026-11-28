"""Phase 9 tests: CLI commands with a fake agent (no API calls)."""
import io

from rich.console import Console

from copilot.agent import AgentResult
from copilot.cli import ChatSession


class FakeAgent:
    def __init__(self):
        self.calls = []

    def run(self, message, history=None):
        self.calls.append((message, list(history or [])))
        hist = list(history or []) + [{"role": "user", "content": message}, {"role": "assistant", "content": "ok"}]
        trace = [{"step": 1, "name": "diff_rules", "arguments": {"scenario_id": "S01"}, "status": "SUCCESS"}]
        return AgentResult(final_text="**Paths narrowed.**", tool_trace=trace, steps=2, latency_s=1.23, history=hist)


def session():
    out = io.StringIO()
    return ChatSession(FakeAgent(), Console(file=out, width=120, force_terminal=False)), out


def test_question_shows_answer_and_latency():
    s, out = session()
    assert s.handle("What changed in S01?") is True
    text = out.getvalue()
    assert "Paths narrowed." in text and "1.2s" in text and "diff_rules" not in text   # trace off by default


def test_trace_on_shows_tool_calls():
    s, out = session()
    s.handle("/trace on")
    s.handle("What changed in S01?")
    assert "diff_rules(scenario_id='S01')" in out.getvalue() and "[SUCCESS]" in out.getvalue()


def test_history_kept_and_reset():
    s, _ = session()
    s.handle("first")
    s.handle("second")
    assert len(s.agent.calls[1][1]) == 2              # second question saw the first exchange
    s.handle("/reset")
    s.handle("third")
    assert s.agent.calls[2][1] == []


def test_scenarios_lists_titles_from_manifest():
    s, out = session()
    s.handle("/scenarios")
    assert "S01" in out.getvalue() and "Narrow ledger path scope" in out.getvalue()


def test_help_unknown_and_quit():
    s, out = session()
    s.handle("/help")
    s.handle("/bogus")
    assert "/trace on|off" in out.getvalue() and "Unknown command" in out.getvalue()
    assert s.handle("") is True and s.handle("/quit") is False


def test_rate_limit_wait_is_reported():
    s, out = session()
    slow = s.agent.run
    def run_with_wait(message, history=None):
        res = slow(message, history)
        res.usage = {"retry_wait_s": 31.4}
        return res
    s.agent.run = run_with_wait
    s.handle("anything")
    assert "31s of that waiting for the provider's rate limit" in out.getvalue()
