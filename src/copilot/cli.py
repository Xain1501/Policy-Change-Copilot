"""Chat CLI (spec Phase 9).  Run:  python -m copilot.cli

Commands: /trace on|off, /scenarios, /reset, /help, /quit
/scenarios reads scenario titles from data/scenarios/manifest.json IN THIS CLI LAYER ONLY -
the titles are printed for the human and never sent to the LLM or exposed through a tool.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from rich.console import Console
from rich.markdown import Markdown
from rich.table import Table

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MANIFEST = PROJECT_ROOT / "data" / "scenarios" / "manifest.json"

HELP = """Ask questions about the policy changes in the dataset, for example:
  What changed in S01?
  How many requests does S10 affect with the sparse logs, and is it risky?
  Walk me through the demo.

Commands:
  /trace on|off   show each tool call and its status before the answer
  /scenarios      list scenario IDs and titles
  /reset          forget the conversation so far
  /help           show this help
  /quit           exit (Ctrl+C or Ctrl+D also work)"""


def _fmt_args(args: dict) -> str:
    def short(v):
        s = json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else repr(v)
        return s if len(s) <= 40 else s[:37] + "..."
    return ", ".join(f"{k}={short(v)}" for k, v in (args or {}).items())


class ChatSession:
    """Holds the conversation state and handles one input line at a time."""

    def __init__(self, agent, console: Console | None = None):
        self.agent = agent
        self.console = console or Console()
        self.history: list[dict] = []
        self.trace = False

    def handle(self, line: str) -> bool:
        """Process one line. Returns False when the user wants to quit."""
        line = line.strip()
        if not line:
            return True
        if line.startswith("/"):
            return self._command(line)
        self._ask(line)
        return True

    def _command(self, line: str) -> bool:
        cmd, *rest = line.split()
        cmd = cmd.lower()
        if cmd in ("/quit", "/exit"):
            return False
        if cmd == "/help":
            self.console.print(HELP)
        elif cmd == "/reset":
            self.history = []
            self.console.print("[green]Conversation cleared.[/green]")
        elif cmd == "/trace":
            if rest and rest[0].lower() in ("on", "off"):
                self.trace = rest[0].lower() == "on"
            self.console.print(f"Tool trace is [bold]{'on' if self.trace else 'off'}[/bold].")
        elif cmd == "/scenarios":
            self._scenarios()
        else:
            self.console.print(f"[yellow]Unknown command {cmd}. Type /help.[/yellow]")
        return True

    def _scenarios(self) -> None:
        try:
            entries = json.loads(MANIFEST.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.console.print("[red]Could not read the scenario list.[/red]")
            return
        table = Table(title="Scenarios")
        table.add_column("ID")
        table.add_column("Title")
        for e in entries:
            table.add_row(e.get("id", "?"), e.get("title", ""))
        self.console.print(table)

    def _ask(self, question: str) -> None:
        try:
            with self.console.status("thinking..."):
                res = self.agent.run(question, history=self.history)
        except KeyboardInterrupt:
            self.console.print("[yellow]Interrupted - question cancelled.[/yellow]")
            return
        self.history = res.history
        if self.trace:
            for t in res.tool_trace:
                self.console.print(f"[dim]  -> {t['name']}({_fmt_args(t['arguments'])})  [{t['status']}][/dim]")
        self.console.print(Markdown(res.final_text))
        tools = len(res.tool_trace)
        wait = (res.usage or {}).get("retry_wait_s") or 0
        waited = f", {wait:.0f}s of that waiting for the provider's rate limit" if wait >= 1 else ""
        self.console.print(f"[dim]({res.latency_s:.1f}s, {res.steps} model call(s), {tools} tool call(s){waited})[/dim]")


def main() -> int:
    console = Console()
    if not (PROJECT_ROOT / ".env").exists():
        console.print("[red]No .env file found.[/red] Create it from the template, then add your API key:\n"
                      "  Linux/macOS:  cp .env.example .env\n"
                      "  Windows:      copy .env.example .env")
        return 1
    from .agent import build_agent
    from .llm import LLMError
    try:
        agent = build_agent()
    except LLMError as exc:
        console.print(f"[red]LLM configuration problem:[/red] {exc}\nCheck your .env file.")
        return 1

    console.print(f"[bold]Policy Change Copilot[/bold]  (model: {agent.llm.model})  - type /help for examples")
    session = ChatSession(agent, console)
    while True:
        try:
            line = console.input("[bold cyan]you> [/bold cyan]")
        except (KeyboardInterrupt, EOFError):
            console.print("\nBye.")
            return 0
        if not session.handle(line):
            console.print("Bye.")
            return 0


if __name__ == "__main__":
    sys.exit(main())
