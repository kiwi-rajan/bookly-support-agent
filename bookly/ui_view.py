"""
Turns one turn's tool trace into what the screen shows:
  - cards: rich UI in the chat (order tracker, refund quote, return confirmation...)
  - steps: the plain-English "agent view" timeline

Everything here is built from tool OUTPUTS, never from the model's text, so the
numbers on screen (dates, refund amounts, ticket IDs) always come from code.
"""

from __future__ import annotations

from dataclasses import asdict

from .agent import TraceEvent
from .tools import Session

STATUS_LABELS = {"processing": "Processing", "in_transit": "In transit", "delivered": "Delivered"}
NOT_ELIGIBLE_TEXT = {
    "OUTSIDE_RETURN_WINDOW": "Outside the 30-day return window",
    "NON_RETURNABLE_FORMAT": "Ebooks and gift cards can't be returned",
    "NOT_DELIVERED": "Not delivered yet",
    "ALREADY_RETURNED": "A return is already in progress",
}


def _money(x: float) -> str:
    return f"${x:,.2f}"


def _order_card(o: dict) -> dict:
    status = o["status"]
    last_label = "Delivered" if status == "delivered" else (
        f"Arrives {o['estimated_delivery'].split(',')[0]}" if o.get("estimated_delivery") else "Delivery")
    return {
        "type": "order",
        "order_id": o["order_id"],
        "status": STATUS_LABELS.get(status, status),
        "progress": [
            {"label": "Ordered", "done": True},
            {"label": "Shipped", "done": status in ("in_transit", "delivered")},
            {"label": last_label, "done": status == "delivered"},
        ],
        "carrier": o.get("carrier"),
        "tracking": o.get("tracking_number"),
        "items": [{"title": i["title"], "format": i["format"], "price": _money(i["price"])} for i in o["items"]],
    }


def _step(ev: TraceEvent) -> dict:
    out, name = ev.output, ev.name
    title, detail, state = name, "", "info"

    if ev.kind == "error":
        title, detail, state = "Something went wrong", out.get("message", ""), "error"
    elif name == "lookup_order":
        if out.get("ok"):
            title, detail, state = "Verified identity", f"{out['order_id']} · order number + email matched", "ok"
        else:
            title, detail, state = "Identity not verified", "No order matches that number + email", "blocked"
    elif name == "check_return_eligibility":
        if not out.get("ok"):
            if out.get("error") == "IDENTITY_NOT_VERIFIED":
                title, detail, state = "Blocked: identity not verified", "Policy check refused to run", "blocked"
            else:
                title, detail, state = "Needs more info", out.get("message", ""), "info"
        elif out.get("eligible"):
            title = "Return policy check"
            detail = (f"Day {out['days_since_delivery']} of {out['return_window_days']} · eligible · "
                      f"{_money(out['refund_amount'])} refund")
            state = "ok"
        else:
            title, state = "Return policy check", "blocked"
            detail = NOT_ELIGIBLE_TEXT.get(out.get("reason_code"), "Not eligible")
            if out.get("reason_code") == "OUTSIDE_RETURN_WINDOW":
                detail = f"Day {out['days_since_delivery']} of {out['return_window_days']} · not eligible"
    elif name == "initiate_return":
        if out.get("ok"):
            title, detail, state = "Return created", f"{out['rma_number']} · {_money(out['refund_amount'])} refund", "ok"
        elif out.get("error") == "CONFIRMATION_REQUIRED":
            title, detail, state = "Blocked: no confirmation yet", "Customer must say yes in a new message", "blocked"
        else:
            title, detail, state = "Blocked: no valid quote", out.get("message", ""), "blocked"
    elif name == "search_help_center":
        hits = [r["title"] for r in out.get("results", [])]
        title = "Searched help center"
        detail, state = (f"Found: {', '.join(hits)}", "ok") if hits else ("No matching article", "info")
    elif name == "send_password_reset":
        title, detail, state = "Password reset sent", "Same reply whether or not the account exists", "ok"
    elif name == "escalate_to_human":
        title, detail, state = "Handed off to a human", f"{out['ticket_id']} · {out['category'].replace('_', ' ')}", "handoff"

    return {"title": title, "detail": detail, "state": state, "raw": asdict(ev)}


def build_turn_view(trace: list[TraceEvent], session: Session) -> dict:
    cards: list[dict] = []
    steps = [_step(ev) for ev in trace]
    seen_orders: set[str] = set()

    for ev in trace:
        out = ev.output
        if ev.kind != "tool" or not out.get("ok"):
            continue
        if ev.name == "lookup_order" and out["order_id"] not in seen_orders:
            seen_orders.add(out["order_id"])
            cards.append(_order_card(out))
        elif ev.name == "check_return_eligibility":
            if out.get("eligible"):
                cards.append({
                    "type": "quote", "quote_id": out["quote_id"], "title": out["item_title"],
                    "item_price": _money(out["item_price"]), "fee": _money(out["return_shipping_fee"]),
                    "refund": _money(out["refund_amount"]), "refund_method": out["refund_method"],
                })
            else:
                cards.append({"type": "policy", "title": out.get("item_title", "This item"),
                              "reason": NOT_ELIGIBLE_TEXT.get(out.get("reason_code"), "Not eligible")})
        elif ev.name == "initiate_return":
            cards.append({"type": "return", "rma": out["rma_number"], "title": out["item_title"],
                          "refund": _money(out["refund_amount"]), "label_url": out["label_url"],
                          "instructions": out["instructions"]})
        elif ev.name == "escalate_to_human":
            cards.append({"type": "ticket", "ticket_id": out["ticket_id"], "expected": out["expected_response"]})
        elif ev.name == "search_help_center" and out.get("results"):
            cards.append({"type": "source", "titles": [r["title"] for r in out["results"]]})

    # A quote shown this turn that hasn't been used yet = the agent is waiting on the customer.
    if any(c["type"] == "quote" and not session.quotes.get(c["quote_id"], {}).get("used") for c in cards):
        steps.append({"title": "Waiting for customer confirmation",
                      "detail": "Money moves only after they say yes", "state": "pending", "raw": None})

    return {"cards": cards, "steps": steps, "blocked_count": sum(s["state"] == "blocked" for s in steps)}
