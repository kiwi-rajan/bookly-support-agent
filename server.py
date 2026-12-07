"""
Web server for the Bookly demo.

The browser page (static/) talks to two endpoints here; this file just connects the page
to the agent. Run:  python server.py   then open http://localhost:8000
"""

from __future__ import annotations

import os
from collections import OrderedDict

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from bookly.agent import BooklyAgent
from bookly.ui_view import build_turn_view

HERE = os.path.dirname(os.path.abspath(__file__))
ACCESS_CODE = os.environ.get("ACCESS_CODE")  # optional: protects a hosted demo from strangers
MAX_SESSIONS = 200

app = FastAPI(title="Bookly Support Agent")
app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")

# One agent (conversation + verified facts) per browser tab, kept in memory.
SESSIONS: "OrderedDict[str, dict]" = OrderedDict()
agent_factory = BooklyAgent  # swapped for a fake in tests


class ChatIn(BaseModel):
    session_id: str = Field(min_length=8, max_length=64)
    message: str = Field(min_length=1, max_length=2000)


class ResetIn(BaseModel):
    session_id: str = Field(min_length=8, max_length=64)


def _check(code: str | None) -> None:
    if ACCESS_CODE and code != ACCESS_CODE:
        raise HTTPException(status_code=401, detail="Access code required")


def _state(session_id: str) -> dict:
    if session_id not in SESSIONS:
        if len(SESSIONS) >= MAX_SESSIONS:
            SESSIONS.popitem(last=False)  # drop the oldest conversation
        SESSIONS[session_id] = {"agent": agent_factory(), "blocked": 0}
    return SESSIONS[session_id]


@app.get("/")
def index():
    return FileResponse(os.path.join(HERE, "static", "index.html"))


@app.get("/api/config")
def config():
    return {"access_code_required": bool(ACCESS_CODE)}


@app.post("/api/chat")
def chat(body: ChatIn, x_access_code: str | None = Header(default=None)):
    _check(x_access_code)
    message = body.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Empty message")

    state = _state(body.session_id)
    agent: BooklyAgent = state["agent"]
    result = agent.chat(message)
    view = build_turn_view(result.trace, agent.session)
    state["blocked"] += view["blocked_count"]

    s = agent.session
    return {
        "reply": result.reply,
        "cards": view["cards"],
        "steps": view["steps"],
        "stats": {"verified": len(s.verified_orders), "returns": len(s.returns),
                  "handoffs": len(s.tickets), "blocked": state["blocked"]},
    }


@app.post("/api/reset")
def reset(body: ResetIn, x_access_code: str | None = Header(default=None)):
    _check(x_access_code)
    SESSIONS.pop(body.session_id, None)
    return {"ok": True}


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8000"))
    host = "0.0.0.0" if "PORT" in os.environ else "127.0.0.1"  # hosted vs. local
    uvicorn.run(app, host=host, port=port)
