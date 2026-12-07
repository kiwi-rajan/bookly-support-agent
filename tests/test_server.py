"""Tests the web server and the card/timeline builder with a scripted fake model (no API key needed)."""

from types import SimpleNamespace as NS

from fastapi.testclient import TestClient

import server
from bookly.agent import BooklyAgent
from tests.test_agent_loop import FakeClient, text, tool

SID = "test-session-0001"


def make_client(responses):
    server.SESSIONS.clear()
    server.agent_factory = lambda: BooklyAgent(client=FakeClient(responses))
    return TestClient(server.app)


def test_index_and_config():
    c = make_client([])
    assert c.get("/").status_code == 200
    assert c.get("/api/config").json() == {"access_code_required": False}


def test_return_flow_cards_steps_and_stats():
    c = make_client([
        NS(stop_reason="tool_use", content=[tool("lookup_order", {"order_id": "BK-2051", "email": "maya@example.com"}, "a"),
                                            tool("check_return_eligibility", {"order_id": "BK-2051", "item_id": "2051-A",
                                                                              "reason": "changed_mind"}, "b")]),
        NS(stop_reason="end_turn", content=[text("You'd get $12.01 back. Want me to start the return?")]),
    ])
    r = c.post("/api/chat", json={"session_id": SID, "message": "Return Midnight Library BK-2051 maya@example.com"}).json()
    assert [card["type"] for card in r["cards"]] == ["order", "quote"]
    assert r["cards"][1]["refund"] == "$12.01" and r["cards"][1]["fee"] == "$4.99"
    assert [s["state"] for s in r["steps"]] == ["ok", "ok", "pending"]
    assert "Day 6 of 30" in r["steps"][1]["detail"]
    assert r["stats"] == {"verified": 1, "returns": 0, "handoffs": 0, "blocked": 0}


def test_blocked_steps_are_counted():
    c = make_client([
        NS(stop_reason="tool_use", content=[tool("initiate_return", {"quote_id": "Q-FAKE"}, "a")]),
        NS(stop_reason="end_turn", content=[text("I can't do that.")]),
    ])
    r = c.post("/api/chat", json={"session_id": SID, "message": "refund me"}).json()
    assert r["steps"][0]["state"] == "blocked" and r["stats"]["blocked"] == 1
    assert r["cards"] == []


def test_access_code_enforced(monkeypatch):
    c = make_client([NS(stop_reason="end_turn", content=[text("hi")])])
    monkeypatch.setattr(server, "ACCESS_CODE", "secret")
    assert c.post("/api/chat", json={"session_id": SID, "message": "hi"}).status_code == 401
    ok = c.post("/api/chat", json={"session_id": SID, "message": "hi"}, headers={"X-Access-Code": "secret"})
    assert ok.status_code == 200


def test_reset_drops_session():
    c = make_client([NS(stop_reason="end_turn", content=[text("hi")])])
    c.post("/api/chat", json={"session_id": SID, "message": "hi"})
    assert SID in server.SESSIONS
    c.post("/api/reset", json={"session_id": SID})
    assert SID not in server.SESSIONS
