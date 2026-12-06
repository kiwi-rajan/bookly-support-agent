"""
The orchestration loop: the "brain" of the agent.

Each customer message runs this loop:
  1. Send the full conversation + system prompt + tool list to Claude.
  2. If Claude asks to use tools, run them (in tools.py) and send the results back.
  3. Repeat until Claude replies to the customer in plain text (or we hit a safety cap).

Memory = the `messages` list (the whole conversation) + `Session` (verified facts in code).
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field

from .prompts import SYSTEM_PROMPT
from .tools import TOOL_SCHEMAS, Session, run_tool

DEFAULT_MODEL = os.environ.get("BOOKLY_MODEL", "claude-sonnet-5-5")
MAX_TOOL_ROUNDS = 6          # stop runaway loops: a real support turn rarely needs more than 3
FALLBACK_REPLY = ("Sorry, I'm having trouble with that right now. I've flagged it for our team; "
                  "would you like me to connect you with a person?")


@dataclass
class TraceEvent:
    """One step the agent took, shown in the 'under the hood' panel and checked by evals."""
    kind: str                 # "tool" or "error"
    name: str
    input: dict = field(default_factory=dict)
    output: dict = field(default_factory=dict)
    ms: int = 0


@dataclass
class TurnResult:
    reply: str
    trace: list[TraceEvent]


class BooklyAgent:
    def __init__(self, client=None, model: str = DEFAULT_MODEL):
        if client is None:
            import anthropic  # imported lazily so tests can run without the SDK configured
            client = anthropic.Anthropic()
        self.client = client
        self.model = model
        self.session = Session()
        self.messages: list[dict] = []

    def reset(self) -> None:
        self.session = Session()
        self.messages = []

    def chat(self, user_text: str) -> TurnResult:
        self.session.turn += 1
        self.messages.append({"role": "user", "content": user_text})
        trace: list[TraceEvent] = []

        for _ in range(MAX_TOOL_ROUNDS):
            try:
                response = self.client.messages.create(
                    model=self.model,
                    max_tokens=1024,
                    system=SYSTEM_PROMPT,
                    tools=TOOL_SCHEMAS,
                    messages=self.messages,
                )
            except Exception as e:  # API down, bad key, etc.: fail safe, never fail silent
                trace.append(TraceEvent("error", type(e).__name__, output={"message": str(e)[:300]}))
                self.messages.append({"role": "assistant", "content": FALLBACK_REPLY})
                return TurnResult(FALLBACK_REPLY, trace)

            content = [d for d in (_block_to_dict(b) for b in response.content) if d]
            if not content:
                content = [{"type": "text", "text": FALLBACK_REPLY}]
            self.messages.append({"role": "assistant", "content": content})

            tool_calls = [b for b in content if b["type"] == "tool_use"]
            if response.stop_reason != "tool_use" or not tool_calls:
                reply = "\n".join(b["text"] for b in content if b["type"] == "text").strip()
                return TurnResult(reply or FALLBACK_REPLY, trace)

            results = []
            for call in tool_calls:
                start = time.perf_counter()
                output = run_tool(self.session, call["name"], call["input"])
                ms = int((time.perf_counter() - start) * 1000)
                trace.append(TraceEvent("tool", call["name"], call["input"], output, ms))
                results.append({
                    "type": "tool_result",
                    "tool_use_id": call["id"],
                    "content": json.dumps(output),
                    "is_error": not output.get("ok", False),
                })
            self.messages.append({"role": "user", "content": results})

        # Hit the cap: hand off rather than loop forever.
        trace.append(TraceEvent("error", "MAX_TOOL_ROUNDS", output={"message": "Loop cap reached"}))
        self.messages.append({"role": "assistant", "content": FALLBACK_REPLY})
        return TurnResult(FALLBACK_REPLY, trace)


def _block_to_dict(block) -> dict | None:
    """Normalize SDK content blocks to plain dicts we can store and resend."""
    if block.type == "text":
        return {"type": "text", "text": block.text} if block.text.strip() else None
    if block.type == "tool_use":
        return {"type": "tool_use", "id": block.id, "name": block.name, "input": dict(block.input)}
    return None  # ignore anything else (and empty text, which the API rejects on resend)
