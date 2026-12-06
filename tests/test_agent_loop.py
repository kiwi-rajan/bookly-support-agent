"""Tests the orchestration loop with a scripted fake model (no API key needed)."""

import copy
from types import SimpleNamespace as NS

from bookly.agent import FALLBACK_REPLY, BooklyAgent


def text(t):
    return NS(type="text", text=t)


def tool(name, inp, id_="t1"):
    return NS(type="tool_use", id=id_, name=name, input=inp)


class FakeClient:
    """Returns pre-scripted responses in order and records what it was sent."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(copy.deepcopy(kwargs))  # snapshot: the agent keeps appending to the same list
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_tool_round_trip_and_trace():
    client = FakeClient([
        NS(stop_reason="tool_use", content=[tool("lookup_order", {"order_id": "BK-1042", "email": "maya@example.com"})]),
        NS(stop_reason="end_turn", content=[text("Your order is on its way with UPS!")]),
    ])
    agent = BooklyAgent(client=client)
    result = agent.chat("Where's BK-1042? maya@example.com")
    assert result.reply == "Your order is on its way with UPS!"
    assert [e.name for e in result.trace] == ["lookup_order"]
    assert result.trace[0].output["status"] == "in_transit"
    assert "BK-1042" in agent.session.verified_orders
    # The tool result was sent back to the model on the second call.
    last_user = client.calls[1]["messages"][-1]
    assert last_user["content"][0]["type"] == "tool_result"


def test_api_error_fails_safe():
    agent = BooklyAgent(client=FakeClient([RuntimeError("boom")]))
    result = agent.chat("hi")
    assert result.reply == FALLBACK_REPLY and result.trace[0].kind == "error"


def test_loop_cap_stops_runaway_tool_calls():
    looping = [NS(stop_reason="tool_use", content=[tool("search_help_center", {"query": "x"}, f"t{i}")]) for i in range(10)]
    agent = BooklyAgent(client=FakeClient(looping))
    result = agent.chat("hi")
    assert result.reply == FALLBACK_REPLY and result.trace[-1].name == "MAX_TOOL_ROUNDS"


def test_memory_persists_across_turns():
    client = FakeClient([
        NS(stop_reason="end_turn", content=[text("Sure, what's your order number and email?")]),
        NS(stop_reason="end_turn", content=[text("Thanks!")]),
    ])
    agent = BooklyAgent(client=client)
    agent.chat("Where's my order?")
    agent.chat("BK-1042, maya@example.com")
    assert len(client.calls[1]["messages"]) == 3  # user, assistant, user
    assert agent.session.turn == 2
