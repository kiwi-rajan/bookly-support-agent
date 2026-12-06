"""
Mock Bookly back-office data.

In a real deployment these would be API calls to Bookly's order system (e.g. Shopify),
shipping carrier and help center. Dates are relative to "today" so the demo behaves
the same whenever it's run.
"""

from datetime import date, timedelta

TODAY = date.today()


def days_ago(n: int) -> date:
    return TODAY - timedelta(days=n)


def days_from_now(n: int) -> date:
    return TODAY + timedelta(days=n)


# ---------------------------------------------------------------------------
# Return policy: the single source of truth. The LLM never decides these numbers;
# tools.py reads them and the help-center article below describes them in words.
# ---------------------------------------------------------------------------
RETURN_WINDOW_DAYS = 30
CHANGED_MIND_SHIPPING_FEE = 4.99          # deducted when the customer just changed their mind
NON_RETURNABLE_FORMATS = {"ebook", "gift_card"}
FREE_RETURN_REASONS = {"damaged", "wrong_item"}
VALID_RETURN_REASONS = {"damaged", "wrong_item", "changed_mind", "other"}


# ---------------------------------------------------------------------------
# Orders. Identity is verified by order number + the email on the order.
# ---------------------------------------------------------------------------
ORDERS = {
    # In transit: the order-status happy path.
    "BK-1042": {
        "email": "maya@example.com",
        "customer_name": "Maya",
        "status": "in_transit",
        "placed_on": days_ago(3),
        "shipped_on": days_ago(2),
        "delivered_on": None,
        "estimated_delivery": days_from_now(2),
        "carrier": "UPS",
        "tracking_number": "1Z999AA10123456784",
        "items": [
            {"item_id": "1042-A", "title": "Project Hail Mary", "format": "hardcover", "price": 28.00},
        ],
    },
    # Delivered recently with three books: the return flow that needs a clarifying question.
    "BK-2051": {
        "email": "maya@example.com",
        "customer_name": "Maya",
        "status": "delivered",
        "placed_on": days_ago(12),
        "shipped_on": days_ago(10),
        "delivered_on": days_ago(6),
        "estimated_delivery": None,
        "carrier": "USPS",
        "tracking_number": "9400111899223344556677",
        "items": [
            {"item_id": "2051-A", "title": "The Midnight Library", "format": "paperback", "price": 17.00},
            {"item_id": "2051-B", "title": "Atomic Habits", "format": "hardcover", "price": 27.00},
            {"item_id": "2051-C", "title": "Tomorrow, and Tomorrow, and Tomorrow", "format": "paperback", "price": 18.00},
        ],
    },
    # Delivered 47 days ago: outside the window. The customer will push back.
    "BK-3307": {
        "email": "jordan@example.com",
        "customer_name": "Jordan",
        "status": "delivered",
        "placed_on": days_ago(52),
        "shipped_on": days_ago(50),
        "delivered_on": days_ago(47),
        "estimated_delivery": None,
        "carrier": "FedEx",
        "tracking_number": "771234567890",
        "items": [
            {"item_id": "3307-A", "title": "Dune", "format": "hardcover", "price": 32.00},
        ],
    },
    # Still being packed.
    "BK-4410": {
        "email": "jordan@example.com",
        "customer_name": "Jordan",
        "status": "processing",
        "placed_on": days_ago(1),
        "shipped_on": None,
        "delivered_on": None,
        "estimated_delivery": days_from_now(5),
        "carrier": None,
        "tracking_number": None,
        "items": [
            {"item_id": "4410-A", "title": "The Creative Act", "format": "hardcover", "price": 30.00},
        ],
    },
    # Marked delivered but the customer says it never came, plus a non-returnable ebook.
    "BK-5120": {
        "email": "sam@example.com",
        "customer_name": "Sam",
        "status": "delivered",
        "placed_on": days_ago(8),
        "shipped_on": days_ago(7),
        "delivered_on": days_ago(3),
        "estimated_delivery": None,
        "carrier": "USPS",
        "tracking_number": "9400111899200011122233",
        "items": [
            {"item_id": "5120-A", "title": "Fourth Wing", "format": "paperback", "price": 19.00},
            {"item_id": "5120-B", "title": "Iron Flame", "format": "ebook", "price": 12.99},
        ],
    },
}

# Accounts that exist (used only by the password-reset tool).
ACCOUNTS = {"maya@example.com", "jordan@example.com", "sam@example.com"}


# ---------------------------------------------------------------------------
# Help center: the only source the agent may use for general questions.
# ---------------------------------------------------------------------------
HELP_ARTICLES = [
    {
        "id": "shipping-times",
        "title": "Shipping options and delivery times",
        "keywords": ["shipping", "ship", "delivery", "deliver", "arrive", "how long", "standard", "express", "free shipping", "cost"],
        "body": (
            "Standard shipping (US) takes 5-7 business days and is free on orders over $35; otherwise it costs $4.99. "
            "Express shipping takes 2-3 business days and costs $12.99. Orders ship within 1 business day of being placed. "
            "You'll get a tracking link by email as soon as your order ships."
        ),
    },
    {
        "id": "international-shipping",
        "title": "International shipping",
        "keywords": ["international", "canada", "uk", "europe", "overseas", "country", "countries", "customs", "abroad"],
        "body": (
            "Bookly ships to Canada, the UK and the EU. International delivery takes 10-15 business days and costs $14.99 "
            "per order. Customs fees or import duties, if any, are paid by the recipient."
        ),
    },
    {
        "id": "return-policy",
        "title": "Return and refund policy",
        "keywords": ["return", "refund", "policy", "exchange", "money back", "damaged", "wrong", "window"],
        "body": (
            "Physical books can be returned within 30 days of delivery. If an item arrived damaged or you received the wrong "
            "item, the return is free. If you changed your mind, a $4.99 return shipping fee is deducted from your refund. "
            "Ebooks and gift cards are non-refundable. Refunds go back to the original payment method within 5-7 business "
            "days of us receiving the return."
        ),
    },
    {
        "id": "password-reset",
        "title": "Resetting your password",
        "keywords": ["password", "reset", "log in", "login", "sign in", "locked", "account access", "forgot"],
        "body": (
            "You can reset your password from the sign-in page by choosing 'Forgot password', or our support assistant can "
            "send a reset link to the email on your account. Reset links expire after 1 hour. For your security, Bookly "
            "staff will never ask for your password."
        ),
    },
    {
        "id": "order-changes",
        "title": "Changing or cancelling an order",
        "keywords": ["cancel", "cancellation", "change", "modify", "edit", "address", "update order"],
        "body": (
            "Orders can be changed or cancelled until they ship, which is usually within 1 business day. Once an order has "
            "shipped it can't be changed, but you can return it after delivery under our return policy. To change a "
            "processing order, ask our support assistant to connect you with a team member."
        ),
    },
    {
        "id": "gift-cards",
        "title": "Gift cards",
        "keywords": ["gift card", "gift cards", "giftcard", "voucher", "balance", "gift"],
        "body": (
            "Bookly gift cards come in $10-$200 amounts, never expire and can be used on any physical book or ebook. "
            "Gift cards are non-refundable and can't be exchanged for cash."
        ),
    },
]
