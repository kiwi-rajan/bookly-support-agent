"""
Tools the agent can call.

Design rule (the thesis in code): the LLM decides WHICH tool to call and fills in what the
customer said. The tool decides everything that involves identity, policy or money.
The model can ask for a refund, but only this file can say yes, and it says how much.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import date

from . import data


# ---------------------------------------------------------------------------
# Session state: what the system knows for sure in this conversation.
# Lives in code, not in the prompt, so the model can't "talk itself" past a check.
# ---------------------------------------------------------------------------
@dataclass
class Session:
    verified_orders: set[str] = field(default_factory=set)   # order IDs proven via order # + email
    quotes: dict[str, dict] = field(default_factory=dict)     # return quotes issued by the policy check
    returns: list[dict] = field(default_factory=list)         # returns actually created
    tickets: list[dict] = field(default_factory=list)         # human handoffs
    reset_emails_sent: list[str] = field(default_factory=list)
    turn: int = 0                                             # customer messages so far (set by the agent loop)


def _norm_order_id(order_id: str) -> str:
    digits = re.sub(r"\D", "", order_id or "")
    return f"BK-{digits}" if digits else ""


def _fmt(d: date | None) -> str | None:
    return d.strftime("%a %b %d, %Y") if d else None


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------
def lookup_order(session: Session, order_id: str, email: str) -> dict:
    """Verify identity (order # + email must match) and return order details."""
    oid = _norm_order_id(order_id)
    order = data.ORDERS.get(oid)
    # Same message whether the order doesn't exist or the email is wrong,
    # so nobody can probe which order numbers are real.
    if not order or order["email"].lower() != (email or "").strip().lower():
        return {
            "ok": False,
            "error": "NOT_VERIFIED",
            "message": "No order matches that order number and email combination.",
        }

    session.verified_orders.add(oid)
    return {
        "ok": True,
        "order_id": oid,
        "customer_name": order["customer_name"],
        "status": order["status"],
        "placed_on": _fmt(order["placed_on"]),
        "shipped_on": _fmt(order["shipped_on"]),
        "delivered_on": _fmt(order["delivered_on"]),
        "estimated_delivery": _fmt(order["estimated_delivery"]),
        "carrier": order["carrier"],
        "tracking_number": order["tracking_number"],
        "items": order["items"],
    }


def check_return_eligibility(session: Session, order_id: str, item_id: str, reason: str) -> dict:
    """Apply the return policy in code. If eligible, issue a quote the agent can act on."""
    oid = _norm_order_id(order_id)
    if oid not in session.verified_orders:
        return {"ok": False, "error": "IDENTITY_NOT_VERIFIED",
                "message": "Verify the customer first with lookup_order (order number + email)."}

    order = data.ORDERS[oid]
    item = next((i for i in order["items"] if i["item_id"] == item_id), None)
    if not item:
        return {"ok": False, "error": "UNKNOWN_ITEM",
                "message": f"Item {item_id} is not on order {oid}. Ask the customer which item they mean.",
                "items_on_order": [{"item_id": i["item_id"], "title": i["title"]} for i in order["items"]]}

    reason = (reason or "").strip().lower()
    if reason not in data.VALID_RETURN_REASONS:
        return {"ok": False, "error": "REASON_REQUIRED",
                "message": "Ask the customer why they're returning it: damaged, wrong_item, changed_mind or other."}

    if any(r["item_id"] == item_id for r in session.returns):
        return {"ok": True, "eligible": False, "reason_code": "ALREADY_RETURNED", "item_title": item["title"],
                "explanation": "A return has already been started for this item."}

    if item["format"] in data.NON_RETURNABLE_FORMATS:
        return {"ok": True, "eligible": False, "reason_code": "NON_RETURNABLE_FORMAT", "item_title": item["title"],
                "explanation": f"{item['format'].replace('_', ' ').title()}s are non-refundable under Bookly policy."}

    if order["status"] != "delivered" or not order["delivered_on"]:
        return {"ok": True, "eligible": False, "reason_code": "NOT_DELIVERED", "item_title": item["title"],
                "explanation": "Returns can only be started after delivery. Share the order status instead."}

    days_since = (data.TODAY - order["delivered_on"]).days
    if days_since > data.RETURN_WINDOW_DAYS:
        return {"ok": True, "eligible": False, "reason_code": "OUTSIDE_RETURN_WINDOW", "item_title": item["title"],
                "days_since_delivery": days_since, "return_window_days": data.RETURN_WINDOW_DAYS,
                "explanation": (f"Delivered {days_since} days ago; the return window is "
                                f"{data.RETURN_WINDOW_DAYS} days. The agent cannot make exceptions. "
                                "If the customer wants an exception reviewed, offer escalate_to_human.")}

    fee = 0.0 if reason in data.FREE_RETURN_REASONS else data.CHANGED_MIND_SHIPPING_FEE
    refund = round(item["price"] - fee, 2)
    quote_id = f"Q-{uuid.uuid4().hex[:6].upper()}"
    session.quotes[quote_id] = {"order_id": oid, "item_id": item_id, "title": item["title"],
                                "reason": reason, "refund_amount": refund, "fee": fee, "used": False,
                                "issued_turn": session.turn}
    return {
        "ok": True, "eligible": True, "reason_code": "ELIGIBLE", "quote_id": quote_id,
        "days_since_delivery": days_since, "return_window_days": data.RETURN_WINDOW_DAYS,
        "item_title": item["title"], "item_price": item["price"], "return_shipping_fee": fee,
        "refund_amount": refund, "refund_method": "original payment method",
        "next_step": "Tell the customer the refund amount and fee, and ask them to confirm before calling initiate_return.",
    }


def initiate_return(session: Session, quote_id: str) -> dict:
    """Create the return. Only works with a quote the policy check issued: amounts come from the quote."""
    quote = session.quotes.get(quote_id)
    if not quote:
        return {"ok": False, "error": "INVALID_QUOTE",
                "message": "No valid quote. Run check_return_eligibility first; refunds can't be created any other way."}
    if quote["used"]:
        return {"ok": False, "error": "QUOTE_ALREADY_USED", "message": "This return was already created."}
    # Confirmation is enforced in code: a refund can't be quoted and executed in the same turn.
    # The customer must have seen the amount and replied before money moves.
    if session.turn <= quote["issued_turn"]:
        return {"ok": False, "error": "CONFIRMATION_REQUIRED",
                "message": "Tell the customer the refund amount and wait for them to confirm in a new message."}

    quote["used"] = True
    rma = f"RMA-{uuid.uuid4().hex[:6].upper()}"
    record = {"rma": rma, **{k: quote[k] for k in ("order_id", "item_id", "title", "reason", "refund_amount")}}
    session.returns.append(record)
    return {
        "ok": True, "rma_number": rma, "item_title": quote["title"], "refund_amount": quote["refund_amount"],
        "label_url": f"https://bookly.example.com/returns/{rma}/label.pdf",
        "instructions": "Print the label, pack the book, and drop it at any carrier location within 14 days.",
        "refund_timing": "Refund to the original payment method within 5-7 business days of receiving the return.",
    }


def search_help_center(session: Session, query: str) -> dict:
    """Simple keyword search over help articles. The agent may only answer policy questions from these."""
    q = (query or "").lower()
    scored = []
    for art in data.HELP_ARTICLES:
        score = sum(2 if " " in kw else 1 for kw in art["keywords"] if kw in q)
        if score:
            scored.append((score, art))
    scored.sort(key=lambda s: -s[0])
    if not scored:
        return {"ok": True, "results": [], "message": "NO_MATCH: no help article covers this. Do not guess; offer a human."}
    return {"ok": True, "results": [{"title": a["title"], "body": a["body"]} for _, a in scored[:2]]}


def send_password_reset(session: Session, email: str) -> dict:
    """Send a reset link. Same reply whether or not the account exists (no account-fishing)."""
    email = (email or "").strip().lower()
    if email in data.ACCOUNTS:
        session.reset_emails_sent.append(email)
    return {"ok": True, "message": "If an account exists for that email, a reset link was sent. It expires in 1 hour."}


def escalate_to_human(session: Session, category: str, summary: str) -> dict:
    """Hand off to a person with a summary, so the customer never has to repeat themselves."""
    ticket = {"ticket_id": f"T-{uuid.uuid4().hex[:5].upper()}", "category": category, "summary": summary}
    session.tickets.append(ticket)
    return {"ok": True, **ticket, "expected_response": "A Bookly team member will reply by email within 4 business hours."}


# ---------------------------------------------------------------------------
# Tool registry + JSON schemas sent to the model
# ---------------------------------------------------------------------------
TOOL_FUNCTIONS = {
    "lookup_order": lookup_order,
    "check_return_eligibility": check_return_eligibility,
    "initiate_return": initiate_return,
    "search_help_center": search_help_center,
    "send_password_reset": send_password_reset,
    "escalate_to_human": escalate_to_human,
}

TOOL_SCHEMAS = [
    {
        "name": "lookup_order",
        "description": ("Verify the customer and fetch an order. Requires BOTH the order number (e.g. BK-1042) and the "
                        "email on the order. Only call it once you have both from the customer; never guess either one."),
        "input_schema": {
            "type": "object",
            "properties": {
                "order_id": {"type": "string", "description": "Order number, e.g. BK-1042"},
                "email": {"type": "string", "description": "Email address the customer gave"},
            },
            "required": ["order_id", "email"],
        },
    },
    {
        "name": "check_return_eligibility",
        "description": ("Check Bookly's return policy for ONE item on a verified order. Returns eligibility, the exact refund "
                        "amount and a quote_id. You need the specific item and the reason; ask the customer if unclear."),
        "input_schema": {
            "type": "object",
            "properties": {
                "order_id": {"type": "string"},
                "item_id": {"type": "string", "description": "item_id from lookup_order, e.g. 2051-A"},
                "reason": {"type": "string", "enum": sorted(data.VALID_RETURN_REASONS)},
            },
            "required": ["order_id", "item_id", "reason"],
        },
    },
    {
        "name": "initiate_return",
        "description": ("Create the return and refund using a quote_id from check_return_eligibility. Only call this AFTER the "
                        "customer has explicitly confirmed the refund amount in their latest message."),
        "input_schema": {
            "type": "object",
            "properties": {"quote_id": {"type": "string"}},
            "required": ["quote_id"],
        },
    },
    {
        "name": "search_help_center",
        "description": ("Search Bookly's help center for general questions (shipping, policies, gift cards, password help, "
                        "order changes). Answer only from what it returns."),
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
    {
        "name": "send_password_reset",
        "description": "Email a password reset link to the address the customer gives.",
        "input_schema": {
            "type": "object",
            "properties": {"email": {"type": "string"}},
            "required": ["email"],
        },
    },
    {
        "name": "escalate_to_human",
        "description": ("Hand the conversation to a human agent with a short summary. Use when the customer asks for a person, "
                        "is very upset, reports a lost/stolen package, requests a policy exception, or the issue is out of scope."),
        "input_schema": {
            "type": "object",
            "properties": {
                "category": {"type": "string",
                             "enum": ["customer_request", "lost_package", "policy_exception", "frustrated_customer", "out_of_scope", "other"]},
                "summary": {"type": "string", "description": "2-3 sentences: who, which order, what happened, what they want"},
            },
            "required": ["category", "summary"],
        },
    },
]


def run_tool(session: Session, name: str, tool_input: dict) -> dict:
    """Execute a tool safely; bad input becomes an error the model can recover from."""
    fn = TOOL_FUNCTIONS.get(name)
    if not fn:
        return {"ok": False, "error": "UNKNOWN_TOOL", "message": f"No tool named {name}."}
    try:
        return fn(session, **tool_input)
    except TypeError as e:
        return {"ok": False, "error": "BAD_ARGUMENTS", "message": str(e)}
