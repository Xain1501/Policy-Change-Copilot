"""Provider-agnostic LLM adapter (spec Phase 4).

The rest of the code uses ONE neutral message format, and this module converts it to
either the Anthropic Messages API or any OpenAI-compatible endpoint (Groq, Gemini, Ollama).

Neutral messages:
    {"role": "user", "content": str}
    {"role": "assistant", "content": str, "tool_calls": [{"id", "name", "arguments": dict}]}
    {"role": "tool", "tool_call_id": str, "name": str, "content": str}    # a tool result
Neutral tool schema:
    {"name": str, "description": str, "parameters": <JSON schema object>}

Settings come from `.env` (never logged): LLM_PROVIDER (anthropic | openai_compat), LLM_MODEL,
ANTHROPIC_API_KEY, or OPENAI_API_KEY + OPENAI_BASE_URL; optional LLM_TIMEOUT, LLM_MAX_TOKENS.

Smoke test:  python -m copilot.llm
"""
from __future__ import annotations

import json
import os
import random
import time
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MAX_RETRIES = 3            # retries after the first attempt, for 429 / 5xx / network errors
MAX_BAD_TOOL_CALL_RETRIES = 2   # retries when the provider rejects a malformed tool call (HTTP 400)
DEFAULT_TIMEOUT_S = 60.0


class LLMError(RuntimeError):
    """A readable, key-free error for configuration, credential or provider problems."""


class _MalformedToolCall(Exception):
    """Internal: the provider rejected the model's tool call as invalid JSON (retryable)."""


def tool_result_message(call_id: str, name: str, content: str) -> dict:
    """Neutral message carrying a tool's output back to the model."""
    return {"role": "tool", "tool_call_id": call_id, "name": name, "content": content}


class LLMClient:
    """One `chat()` method that hides the differences between providers."""

    def __init__(self, provider: str | None = None, model: str | None = None, env_file: Path | None = None):
        load_dotenv(env_file or PROJECT_ROOT / ".env", override=False)
        self.provider = (provider or os.getenv("LLM_PROVIDER", "anthropic")).strip().lower()
        self.model = (model or os.getenv("LLM_MODEL", "")).strip()
        self.timeout = float(os.getenv("LLM_TIMEOUT", DEFAULT_TIMEOUT_S))
        self.max_tokens = int(os.getenv("LLM_MAX_TOKENS", "1024"))
        if not self.model:
            raise LLMError("LLM_MODEL is not set in .env")

        if self.provider == "anthropic":
            import anthropic
            key = os.getenv("ANTHROPIC_API_KEY", "").strip()
            if not key:
                raise LLMError("ANTHROPIC_API_KEY is missing in .env")
            self._sdk = anthropic
            self._client = anthropic.Anthropic(api_key=key, timeout=self.timeout, max_retries=0)
        elif self.provider == "openai_compat":
            import openai
            key = os.getenv("OPENAI_API_KEY", "").strip()
            base_url = os.getenv("OPENAI_BASE_URL", "").strip() or None
            if not key:
                raise LLMError("OPENAI_API_KEY is missing in .env")
            self._sdk = openai
            self._client = openai.OpenAI(api_key=key, base_url=base_url, timeout=self.timeout, max_retries=0)
        else:
            raise LLMError(f"unknown LLM_PROVIDER {self.provider!r} (use 'anthropic' or 'openai_compat')")

    # ------------------------------------------------------------------ public API
    def chat(self, messages: list[dict], tools: list[dict] | None = None, system: str | None = None) -> dict:
        """Send a conversation; returns {"text", "tool_calls", "usage", "raw"}.

        `usage` also reports `retries` and `retry_wait_s` (time spent waiting after rate
        limits / server errors), so slow answers can be explained honestly.
        """
        call = self._chat_anthropic if self.provider == "anthropic" else self._chat_openai
        waits: list[float] = []
        bad_tool_calls = 0
        while True:
            # Retry with a little randomness if the provider rejected a malformed tool call
            # (temperature 0 would very likely repeat exactly the same broken output).
            temperature = 0.0 if bad_tool_calls == 0 else 0.6
            try:
                out = self._with_retry(lambda: call(messages, tools or [], system, temperature), waits)
                break
            except _MalformedToolCall as exc:
                bad_tool_calls += 1
                if bad_tool_calls > MAX_BAD_TOOL_CALL_RETRIES:
                    raise LLMError(f"{self.provider}: {exc} — the model kept producing invalid tool calls") from None
        out["usage"] = {**(out.get("usage") or {}), "retries": len(waits) + bad_tool_calls,
                        "retry_wait_s": round(sum(waits), 1), "bad_tool_call_retries": bad_tool_calls}
        return out

    # ------------------------------------------------------------------ retry
    def _with_retry(self, fn, waits: list[float]):
        sdk = self._sdk
        for attempt in range(MAX_RETRIES + 1):
            try:
                return fn()
            except sdk.AuthenticationError:
                raise LLMError(f"{self.provider}: authentication failed (HTTP 401) — check the API key in .env") from None
            except (sdk.RateLimitError, sdk.InternalServerError, sdk.APIConnectionError, sdk.APITimeoutError) as exc:
                if attempt == MAX_RETRIES:
                    raise LLMError(f"{self.provider}: {self._describe(exc)} — gave up after {MAX_RETRIES} retries") from None
                waits.append(self._backoff(attempt, exc))
                time.sleep(waits[-1])
            except sdk.APIStatusError as exc:
                status = getattr(exc, "status_code", None)
                if status == 400 and self._is_malformed_tool_call(exc):
                    raise _MalformedToolCall(self._describe(exc)) from None
                if status is not None and status >= 500 and attempt < MAX_RETRIES:
                    waits.append(self._backoff(attempt, exc))
                    time.sleep(waits[-1])
                    continue
                raise LLMError(f"{self.provider}: {self._describe(exc)}") from None

    @staticmethod
    def _backoff(attempt: int, exc: Exception) -> float:
        """Exponential backoff (1s, 2s, 4s + jitter), honouring a short Retry-After header."""
        headers = getattr(getattr(exc, "response", None), "headers", None) or {}
        try:
            retry_after = float(headers.get("retry-after", ""))
        except ValueError:
            retry_after = 0.0
        return min(max(2 ** attempt + random.random(), retry_after), 30.0)

    @staticmethod
    def _is_malformed_tool_call(exc: Exception) -> bool:
        """Provider rejected the model's own tool call (Groq: code 'tool_use_failed')."""
        body = getattr(exc, "body", None)
        err = body.get("error", body) if isinstance(body, dict) else {}
        code = (err.get("code") if isinstance(err, dict) else None) or getattr(exc, "code", None)
        text = f"{code} {err.get('message', '') if isinstance(err, dict) else ''} {exc}".lower()
        return code == "tool_use_failed" or "tool call" in text

    @staticmethod
    def _describe(exc: Exception) -> str:
        status = getattr(exc, "status_code", None)
        body = getattr(exc, "body", None)
        detail = ""
        if isinstance(body, dict):
            err = body.get("error", body)
            detail = err.get("message", "") if isinstance(err, dict) else str(err)
        label = f"HTTP {status}" if status else exc.__class__.__name__
        return f"{label} {detail}".strip()[:300]

    # ------------------------------------------------------------------ Anthropic
    def _chat_anthropic(self, messages, tools, system, temperature=0.0):
        out = []
        for m in messages:
            if m["role"] == "user":
                out.append({"role": "user", "content": m["content"]})
            elif m["role"] == "assistant":
                blocks = [{"type": "text", "text": m["content"]}] if m.get("content") else []
                blocks += [{"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["arguments"]}
                           for c in m.get("tool_calls", [])]
                out.append({"role": "assistant", "content": blocks})
            elif m["role"] == "tool":
                block = {"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"]}
                if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list):
                    out[-1]["content"].append(block)        # several results go in one user turn
                else:
                    out.append({"role": "user", "content": [block]})
        kwargs = {"model": self.model, "max_tokens": self.max_tokens, "messages": out}
        if system:
            kwargs["system"] = system
        if tools:
            kwargs["tools"] = [{"name": t["name"], "description": t["description"],
                                "input_schema": t["parameters"]} for t in tools]
        resp = self._client.messages.create(**kwargs)
        text = "".join(b.text for b in resp.content if b.type == "text")
        calls = [{"id": b.id, "name": b.name, "arguments": dict(b.input or {})}
                 for b in resp.content if b.type == "tool_use"]
        usage = {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens}
        return {"text": text, "tool_calls": calls, "usage": usage, "raw": resp}

    # ------------------------------------------------------------------ OpenAI-compatible
    def _chat_openai(self, messages, tools, system, temperature=0.0):
        out = [{"role": "system", "content": system}] if system else []
        for m in messages:
            if m["role"] == "user":
                out.append({"role": "user", "content": m["content"]})
            elif m["role"] == "assistant":
                msg = {"role": "assistant", "content": m.get("content") or None}
                if m.get("tool_calls"):
                    msg["tool_calls"] = [{"id": c["id"], "type": "function",
                                          "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}}
                                         for c in m["tool_calls"]]
                out.append(msg)
            elif m["role"] == "tool":
                out.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": m["content"]})
        kwargs = {"model": self.model, "messages": out, "max_tokens": self.max_tokens, "temperature": temperature}
        if tools:
            kwargs["tools"] = [{"type": "function", "function": {
                "name": t["name"], "description": t["description"], "parameters": t["parameters"]}} for t in tools]
        resp = self._client.chat.completions.create(**kwargs)
        msg = resp.choices[0].message
        calls = []
        for c in msg.tool_calls or []:
            try:
                args = json.loads(c.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {"_unparsed_arguments": c.function.arguments}
            calls.append({"id": c.id, "name": c.function.name, "arguments": args if isinstance(args, dict) else {}})
        u = resp.usage
        usage = {"input_tokens": getattr(u, "prompt_tokens", None), "output_tokens": getattr(u, "completion_tokens", None)}
        return {"text": msg.content or "", "tool_calls": calls, "usage": usage, "raw": resp}


# ---------------------------------------------------------------------- smoke test
ECHO_TOOL = {
    "name": "echo",
    "description": "Echoes back the given text. Use it whenever the user asks you to echo something.",
    "parameters": {"type": "object", "properties": {"text": {"type": "string", "description": "Text to echo"}},
                   "required": ["text"]},
}


def _smoke() -> int:
    try:
        llm = LLMClient()
    except LLMError as exc:
        print(f"CONFIG ERROR: {exc}")
        return 1
    print(f"provider={llm.provider} model={llm.model}")
    try:
        t0 = time.perf_counter()
        r1 = llm.chat([{"role": "user", "content": "Reply with the single word OK"}])
        print(f"[1] plain reply: {r1['text'].strip()!r}  ({time.perf_counter() - t0:.1f}s, usage={r1['usage']})")

        t0 = time.perf_counter()
        msgs = [{"role": "user", "content": "Use the echo tool to echo the text 'hello copilot'."}]
        r2 = llm.chat(msgs, tools=[ECHO_TOOL])
        if not r2["tool_calls"]:
            print(f"[2] FAIL: model answered without calling the tool: {r2['text']!r}")
            return 2
        call = r2["tool_calls"][0]
        print(f"[2] tool call: {call['name']}({call['arguments']})")
        msgs += [{"role": "assistant", "content": r2["text"], "tool_calls": r2["tool_calls"]},
                 tool_result_message(call["id"], call["name"], json.dumps({"echo": call["arguments"].get("text")}))]
        r3 = llm.chat(msgs, tools=[ECHO_TOOL])
        print(f"[3] reply after tool result: {r3['text'].strip()!r}  ({time.perf_counter() - t0:.1f}s)")
    except LLMError as exc:
        print(f"LLM ERROR: {exc}")
        return 3
    ok = "ok" in r1["text"].lower() and call["name"] == "echo"
    print("SMOKE TEST PASSED" if ok else "SMOKE TEST: unexpected output, see above")
    return 0 if ok else 4


if __name__ == "__main__":
    raise SystemExit(_smoke())
