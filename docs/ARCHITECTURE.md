# Architecture — Policy Change Copilot

## 1. Overview

```mermaid
flowchart LR
    U[User in CLI] -->|question| A[Agent loop<br/>agent.py]
    A -->|messages + 6 tool schemas| L[LLM<br/>via llm.py adapter]
    L -->|tool calls or final text| A
    A -->|run tool| T[Tools<br/>tools.py]
    T -->|every path| S[Sandbox<br/>sandbox.py]
    S --> D[(data/ scenarios,<br/>observations,<br/>real Istio policies)]
    T --> P[policy.py<br/>parse + normalize]
    T --> F[diff.py<br/>semantic diff]
    T --> B[backend.py<br/>builtin engine<br/>or external plug-in]
    B --> E[bounds.py + evaluator.py<br/>three-valued engine]
    T --> X[explain.py<br/>LLM text + number verifier]
    X -.->|explanation call| L
    A -->|final answer| G{Number guard}
    G -->|grounded| U
    G -->|ungrounded: retry once,<br/>then verified fallback| U
    A -.->|one JSON line per run| TR[(traces/)]
    S -. blocks .-> M[(manifest.json<br/>ground truth)]
```

The **LLM decides** which tools to call, in which order and with which arguments. The code only executes
tools, enforces guardrails and records traces. The LLM never sees raw request logs or the ground-truth manifest.

## 2. The agent loop (`agent.py`)

1. Send the conversation, the system prompt and the 6 tool schemas to the LLM.
2. If the reply contains tool calls: run each tool, append its JSON result (truncated to 6,000 chars with a
   `truncated` flag), and go back to 1.
3. If the reply is plain text: run the **final-answer number guard** (section 5) and return the answer.
4. Stop after `max_steps = 8` LLM calls with a clear "could not finish" message. LLM failures produce an
   apology, never a crash.

Every run appends one JSON line to `traces/session_<timestamp>.jsonl` (question, tool calls + arguments +
statuses, answer, latency, tokens, rate-limit waiting, guard outcome).

## 3. Tools (`tools.py`)

| Tool | Purpose | Returns |
|---|---|---|
| `list_datasets` | discover what exists | scenario IDs (no titles/labels) and observation-set names + accepted aliases |
| `load_policies` | inspect a policy pair | per side: policy names, actions, rule counts, warnings, or UNSUPPORTED/ERROR details |
| `diff_rules` | WHAT changed | policies added/removed, action changes, field-level changes, `summary_lines`, `semantic_equal` |
| `compute_bounds` | HOW MANY requests flip | `lower`, `upper`, `total`, newly denied/allowed, possible count, percentages; or UNSUPPORTED/ERROR/INCONSISTENT |
| `explain_result` | plain-English explanation | verified text (or template fallback) |
| `demo_walkthrough` | scripted demo | S01 on sparse → partial → complete, widths, takeaway facts |

Every tool returns a JSON-serializable dict with a `status`, **never raises** (bad arguments and exceptions
become `ERROR`), and resolves every path through the sandbox. Tool descriptions say when to use and when *not*
to use each tool — they are part of the project's "training" (see `docs/PROMPT_ITERATIONS.md`).

## 4. Engine semantics in plain words (`policy.py`, `evaluator.py`, `bounds.py`)

- **Supported subset:** ALLOW/DENY policies whose rules use `principals`, `namespaces`, `methods`, `paths` and
  their `not…` forms. Anything else (e.g. `when`, `hosts`, `ports`, `requestPrincipals`, CUSTOM action, path
  templates) makes the analysis **UNSUPPORTED** — reported as "valid Istio, not supported by this tool; do not
  edit the policy to get around it". Dry-run policies are not enforced by Istio and are left out by default.
- **Matching:** `*` matches anything, `prefix*`, `*suffix`, otherwise exact (case-sensitive).
- **Three-valued logic:** a missing request field makes a check **Unknown** instead of true/false.
  AND: any False → False, else any Unknown → Unknown. OR: any True → True, else any Unknown → Unknown.
- **Istio decision order:** a matching DENY policy denies; otherwise, if any ALLOW policy exists, one must match.
  The result is ALLOW, DENY or UNKNOWN.
- **Bounds:** for every recorded request compare the old and new decision.
  `lower` = definitely changed (both known and different);
  `upper` = `lower` + possibly changed (at least one decision UNKNOWN).
  If the old and new policy sets are semantically identical, the answer is 0/0 immediately (otherwise the same
  unknown would be counted twice).
- **Soundness:** the true number of changed requests always lies in `[lower, upper]`; this is tested request by
  request against the complete logs.

## 5. Grounding guardrails

| Guardrail | Where | What it prevents |
|---|---|---|
| Tool-only numbers (prompt rules 1, 8–10) | system prompt | the model estimating or inventing counts |
| Explanation verifier | `explain.py` | an explanation containing any number not in the (slimmed) tool result → retry once → deterministic template |
| **Final-answer number guard** | `agent.py` | a final answer containing a number not in any tool output of that run (IDs and integers ≤ 10 exempt) → retry once naming the numbers → verified `explain_result` text or deterministic template |
| Sandbox | `sandbox.py` | reading `manifest.json` (ground truth), `.env` (secrets), anything outside the dataset folders |
| No labels in tool output | `tools.py` | `list_datasets` strips folder suffixes such as `_narrow_path` that would hint at answers |
| Provider robustness | `llm.py` | rate limits, server errors and malformed tool calls (retried with backoff / higher temperature) |

## 6. LLM adapter (`llm.py`)

One neutral message format is converted to either the Anthropic Messages API (tool_use / tool_result blocks)
or any OpenAI-compatible endpoint (role="tool" messages). Settings come from `.env`; keys are never logged.
Retries: up to 3 with exponential backoff (honouring Retry-After) for 429/5xx/network/timeouts, and up to 2 at
temperature 0.6 when the provider rejects a malformed tool call. Usage includes tokens, retries and time spent
waiting for rate limits, including LLM calls made inside tools.

## 7. Pluggable bounds engine (`backend.py`)

`compute_bounds` calls `get_backend()`. `BOUNDS_BACKEND=builtin` (default) uses this project's own engine.
`BOUNDS_BACKEND=external` selects `ExternalBackend`, an extension point for plugging in a different bounds
engine (for example a tighter one) without touching the agent, tools or evaluation. It is not wired; its
docstring is the contract: same inputs (normalized policies + observation records), same output keys and
meaning, soundness, and exact agreement with the builtin engine on complete logs (contract test included,
skipped until an engine is plugged in).
