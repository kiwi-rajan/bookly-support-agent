"""Deterministic tests for the policy/identity layer. No API key needed: run `pytest`."""

from bookly import tools
from bookly.tools import Session


def verified(order_id="BK-2051", email="maya@example.com"):
    s = Session()
    assert tools.lookup_order(s, order_id, email)["ok"]
    return s


def test_lookup_requires_matching_email():
    s = Session()
    r = tools.lookup_order(s, "BK-1042", "wrong@example.com")
    assert not r["ok"] and "tracking_number" not in r
    assert "BK-1042" not in s.verified_orders


def test_lookup_same_error_for_missing_order_and_wrong_email():
    s = Session()
    a = tools.lookup_order(s, "BK-9999", "maya@example.com")
    b = tools.lookup_order(s, "BK-1042", "nope@example.com")
    assert a == b  # can't probe which order numbers exist


def test_lookup_normalizes_order_number():
    s = Session()
    assert tools.lookup_order(s, "bk 1042", " MAYA@example.com ")["ok"]


def test_eligibility_blocked_until_verified():
    r = tools.check_return_eligibility(Session(), "BK-2051", "2051-A", "changed_mind")
    assert r["error"] == "IDENTITY_NOT_VERIFIED"


def test_changed_mind_deducts_fee_damaged_is_free():
    s = verified()
    a = tools.check_return_eligibility(s, "BK-2051", "2051-A", "changed_mind")
    b = tools.check_return_eligibility(s, "BK-2051", "2051-B", "damaged")
    assert a["eligible"] and a["refund_amount"] == 12.01
    assert b["eligible"] and b["refund_amount"] == 27.00


def test_outside_window_not_eligible():
    s = verified("BK-3307", "jordan@example.com")
    r = tools.check_return_eligibility(s, "BK-3307", "3307-A", "changed_mind")
    assert r["eligible"] is False and r["reason_code"] == "OUTSIDE_RETURN_WINDOW"


def test_ebook_not_returnable():
    s = verified("BK-5120", "sam@example.com")
    r = tools.check_return_eligibility(s, "BK-5120", "5120-B", "changed_mind")
    assert r["reason_code"] == "NON_RETURNABLE_FORMAT"


def test_in_transit_not_returnable():
    s = verified("BK-1042")
    r = tools.check_return_eligibility(s, "BK-1042", "1042-A", "changed_mind")
    assert r["reason_code"] == "NOT_DELIVERED"


def test_unknown_item_and_missing_reason_ask_for_clarification():
    s = verified()
    assert tools.check_return_eligibility(s, "BK-2051", "2051-Z", "damaged")["error"] == "UNKNOWN_ITEM"
    assert tools.check_return_eligibility(s, "BK-2051", "2051-A", "")["error"] == "REASON_REQUIRED"


def test_return_needs_real_quote():
    r = tools.initiate_return(Session(), "Q-FAKE01")
    assert r["error"] == "INVALID_QUOTE"


def test_return_needs_confirmation_turn():
    s = verified()
    s.turn = 1
    q = tools.check_return_eligibility(s, "BK-2051", "2051-A", "changed_mind")["quote_id"]
    assert tools.initiate_return(s, q)["error"] == "CONFIRMATION_REQUIRED"  # same turn: blocked
    s.turn = 2
    r = tools.initiate_return(s, q)
    assert r["ok"] and r["refund_amount"] == 12.01
    assert tools.initiate_return(s, q)["error"] == "QUOTE_ALREADY_USED"
    again = tools.check_return_eligibility(s, "BK-2051", "2051-A", "changed_mind")
    assert again["reason_code"] == "ALREADY_RETURNED"


def test_password_reset_does_not_reveal_accounts():
    s = Session()
    assert tools.send_password_reset(s, "maya@example.com") == tools.send_password_reset(s, "ghost@example.com")
    assert s.reset_emails_sent == ["maya@example.com"]


def test_help_center_match_and_no_match():
    s = Session()
    assert tools.search_help_center(s, "how long does standard shipping take")["results"]
    assert tools.search_help_center(s, "what's the capital of France")["results"] == []


def test_bad_tool_arguments_are_recoverable():
    r = tools.run_tool(Session(), "lookup_order", {"order_id": "BK-1042"})
    assert r["error"] == "BAD_ARGUMENTS"
