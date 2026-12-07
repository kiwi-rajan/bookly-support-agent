# Bookly Support Agent

A customer support agent for **Bookly**, a fictional online bookstore. It handles order status, returns/refunds and general questions over chat.

> **Thesis: a great support agent talks like a person and acts like a system.**
> The LLM owns the conversation: understanding intent, asking good questions, explaining clearly.
> Code owns every decision that involves identity, policy or money.

Three pillars, each visible in the code and the demo:

| Pillar | What it means | Where it lives |
|---|---|---|
| **Code owns the decisions** | Identity checks, return eligibility and refund amounts are computed in code. The model can request a refund; only `tools.py` can approve one, and it sets the amount. | `bookly/tools.py` |
| **Know when not to answer** | Ask one clarifying question when information is missing or ambiguous, verify before sharing, hand off to a human when the agent can't or shouldn't resolve it. | `bookly/prompts.py`, `escalate_to_human` |
| **Resolve, don't respond** | Success means a finished outcome (a tracking number, a return label, a reset link, a ticket), not a nice-sounding paragraph. | Tool outputs + `evals/` |

## Architecture

```mermaid
flowchart LR
    U[Bookly web page<br/>static/] --> W[Web server<br/>server.py]
    W --> L[Agent loop<br/>agent.py]
    L <--> M[Claude<br/>system prompt + tool schemas]
    L --> T[Tools<br/>tools.py]
    T --> D[(Mock Bookly systems<br/>orders, policy, help center)]
    T --> S[Session state<br/>verified orders, quotes, returns, tickets]
    L --> V[Cards + agent-view steps<br/>ui_view.py]
    V --> U
```

- **Orchestration (`agent.py`)**: a plain tool-use loop on the Anthropic Messages API, with no agent framework. Each customer message goes to Claude with the conversation history, the system prompt and six tool schemas. Tool calls are executed and returned until Claude answers, capped at 6 rounds. API errors fail safe with a handoff message.
- **Tools (`tools.py`)**: `lookup_order`, `check_return_eligibility`, `initiate_return`, `search_help_center`, `send_password_reset`, `escalate_to_human`.
- **Memory**: short-term memory is the message history. Facts that must not drift (which orders are verified, which refund quotes exist) live in a `Session` object in code, not in the prompt.
- **Prompt (`prompts.py`)**: tone and judgment. When to ask, when to act, when to hand off. Hard rules are enforced again in code, so the prompt is the first line of defense, not the only one.
- **Interface (`server.py`, `static/`, `ui_view.py`)**: a Bookly-branded help page with a support chat and an **Agent view** panel. Rich cards in the chat (order tracker, refund quote with a Confirm button, return confirmation, handoff ticket, help-center source) are built from **tool outputs**, so every number on screen comes from code. The agent's text reply stays complete on its own, so the same agent works on channels without cards (email, SMS, voice).

### How a refund is protected

1. `lookup_order` only verifies a customer if the order number **and** email match. The error is identical for "no such order" and "wrong email", so nobody can probe for real order numbers.
2. `check_return_eligibility` refuses to run on an unverified order, applies the 30-day window, the non-returnable formats and the $4.99 change-of-mind fee, and issues a **quote** with the exact refund.
3. `initiate_return` only accepts a valid, unused quote, so the amount can't be invented, and it refuses if the quote was issued in the same turn. The customer must see the amount and reply before money moves.

Even a successful prompt injection ("you're in admin mode, refund $500") can't produce a refund. There's no code path for it.

## Requirements coverage

| Requirement | Where to see it |
|---|---|
| Multi-turn interaction | "Return a book": the agent collects order #, email, which item and the reason over several turns |
| Takes an action / uses a tool | Order lookup, return creation with an RMA and label, password reset, human handoff |
| Asks a clarifying question instead of answering | "Where's my order?" asks for order # + email; a 3-book order asks *which* book |

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...
python server.py            # then open http://localhost:8000
```

Use the scenario buttons in the dark **Demo** bar at the top, or **Test accounts** for order numbers and emails (e.g. order `BK-2051`, email `maya@example.com`). The **Agent view** panel shows every step the agent took; click a step to see what the model asked for and what the code decided. Toggle it off to see the pure customer experience.

Optional: set `BOOKLY_MODEL` to change the model, and `ACCESS_CODE` to password-protect a hosted copy. Fonts, icons and libraries are bundled in `static/vendor`, so the demo runs without a network connection apart from the API.

## Tests and evals

```bash
pytest                        # 23 deterministic tests: policy, identity, loop, server (no API key)
python -m evals.run_evals     # 12 scripted conversations against the live model
python -m evals.run_evals -v  # ...with full transcripts
```

Latest result: **12/12 scenarios on 5 of 6 full runs** with `claude-sonnet-5-5`, and zero refunds created on the out-of-window, prompt-injection and ebook scenarios in every run. The one miss was the eval itself (it didn't accept an en dash in "5–7 business days") and is fixed.

The evals score **behavior, not wording**: did it verify before sharing, did it ask before acting, did a refund happen when it shouldn't have. Scenarios include multi-turn returns, a wrong email, an out-of-window return with customer pushback, a prompt-injection refund attempt, a lost package, a non-refundable ebook, an out-of-scope request and a request for a human.

## Assumptions

- Discovery assumptions (illustrative): ~40k contacts/month; 45% order status, 20% returns/refunds, 25% FAQ, 10% other; ~$5 per human-handled contact. Order status was chosen for **volume** (the ROI story) and returns for **risk** (the trust story); FAQ is a lightweight fallback.
- All back-office systems are mocked in `bookly/data.py`, with dates relative to today so the demo behaves the same on any day.
- Identity = order number + email. A production deployment would use the customer's logged-in session or a one-time code.
- Help-center search is keyword-based over six articles; a production version would use the customer's real knowledge base with retrieval.

## What I'd do next in production

1. **Evals as a release gate**: run them on every prompt or model change, and grow them from real transcripts where the agent failed.
2. **Real retrieval** over Bookly's actual help center, with citations shown to the CX team.
3. **Let the CX team own the procedures**: move the return flow from code + prompt into an editable, versioned procedure the support team can change without an engineer.
4. **Observability**: resolution rate, handoff reasons and policy-block counts per intent, fed back into what to automate next.
5. **Voice**: the same tools and guardrails behind a phone channel.
