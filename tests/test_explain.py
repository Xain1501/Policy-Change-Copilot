"""Phase 7 tests: grounding verifier, template fallback, retry logic (offline; live test marked `llm`)."""
import pytest
from conftest import SUCCESS_IDS, run

from copilot.explain import explain_result, numbers_in, template_explanation, verify_numbers
from copilot.llm import LLMError

def s01_sparse():
    return run("S01", "sparse")          # lower 2, upper 196, total 1000


class ScriptedLLM:
    def __init__(self, *texts):
        self.texts, self.calls = list(texts), 0

    def chat(self, messages, tools=None, system=None):
        self.calls += 1
        nxt = self.texts.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return {"text": nxt, "tool_calls": []}


# ---------------------------------------------------------------- verifier
def test_numbers_in_handles_thousands_and_decimals():
    assert numbers_in("2 of 1,000 requests (0.2%) and 19.6 percent") == {2.0, 1000.0, 0.2, 19.6}


def test_verifier_accepts_grounded_text():
    ok, bad = verify_numbers("Between 2 and 196 of 1,000 requests (0.2% to 19.6%) may flip.", s01_sparse())
    assert ok and bad == []


def test_verifier_rejects_invented_number():
    ok, bad = verify_numbers("Roughly 150 requests are affected, out of 1000.", s01_sparse())
    assert not ok and bad == ["150"]


def test_verifier_allows_number_words():
    assert verify_numbers("Two requests definitely change and one more might.", s01_sparse())[0]


def test_verifier_uses_diff_numbers_too():
    diff = {"summary_lines": ["Policy 'api-allow', rule 1: paths: removed ['/api/v1/*']"]}
    assert not verify_numbers("Rule 1 changed.", {"status": "SUCCESS"})[0]        # "1" not in the result alone
    assert verify_numbers("Rule 1 changed /api/v1/*.", {"status": "SUCCESS"}, diff)[0]


# ---------------------------------------------------------------- template (all statuses), and it verifies
@pytest.mark.parametrize("sid, obs", [(s, o) for s in SUCCESS_IDS for o in ("complete", "partial", "sparse")]
                         + [("S13", "sparse"), ("S14", "partial"), ("S01", "corrupt")])
def test_template_is_always_grounded(sid, obs):
    res = run(sid, obs)
    text = template_explanation(res)
    assert text and verify_numbers(text, res)[0], text


def test_template_content_per_status():
    assert "Between 2 and 196 of 1000" in template_explanation(s01_sparse())
    assert "Exactly 19 of 1000" in template_explanation(run("S01", "complete"))
    assert "semantically identical" in template_explanation(run("S12", "partial"))
    assert "source.requestPrincipals" in template_explanation(run("S13", "sparse"))
    assert "YAML parse error" in template_explanation(run("S14", "partial"))
    assert "5 of 60 records" in template_explanation(run("S01", "corrupt"))
    assert "not a compute_bounds result" in template_explanation({"status": "WHAT"})


# ---------------------------------------------------------------- LLM path with retry + fallback
def test_good_llm_text_is_used():
    llm = ScriptedLLM("Between 2 and 196 of 1000 requests could flip; lower means definite, upper means possible.")
    out = explain_result(s01_sparse(), llm=llm)
    assert out["fallback_used"] is False and out["verified"] and out["attempts"] == 1


def test_retry_once_then_success():
    llm = ScriptedLLM("About 150 requests flip.", "Between 2 and 196 of 1000 requests could flip.")
    out = explain_result(s01_sparse(), llm=llm)
    assert out["fallback_used"] is False and out["attempts"] == 2 and out["rejected_numbers"] == ["150"]


def test_two_failures_fall_back_to_template():
    llm = ScriptedLLM("About 150 requests flip.", "Maybe 300 requests.")
    out = explain_result(s01_sparse(), llm=llm)
    assert out["fallback_used"] is True and out["text"] == template_explanation(s01_sparse())
    assert llm.calls == 2 and out["rejected_numbers"] == ["150", "300"]


def test_llm_error_falls_back():
    out = explain_result(s01_sparse(), llm=ScriptedLLM(LLMError("down")))
    assert out["fallback_used"] is True


@pytest.mark.llm
def test_live_explanation_s01_partial():
    """Manual acceptance with the real model. Run with: pytest -m llm -k live_explanation -s"""
    from copilot.llm import LLMClient
    out = explain_result(run("S01", "partial"), llm=LLMClient())
    print("\n", out)
    assert out["verified"]
