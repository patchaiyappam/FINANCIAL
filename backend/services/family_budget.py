"""Read-only family budget guidance. Only the normal loan and sale routes move assets."""
import math
import re

from engine.monthly_processor import _amortized_emi
from models.constants import (LOAN_INTEREST_RATE, LOAN_TERM_MONTHS, LOAN_TERM_OPTIONS,
                              LOAN_MIN_AMOUNT, MONTHLY_INCOME, MAX_EMI_TO_INCOME,
                              MAX_TOTAL_DEBT_MULTIPLE, SELL_PENALTY_RATE)
from models.negotiation_intents import _MONEY, _money_to_int


def rupees(value):
    value = round(value, 2)
    whole, fraction = f"{abs(value):.2f}".split(".")
    tail = whole[-3:]
    head = whole[:-3]
    while head:
        tail = head[-2:] + "," + tail
        head = head[:-2]
    return ("−" if value < 0 else "") + "₹" + tail + ("" if fraction == "00" else "." + fraction)


def loan_limits(loans, used):
    outstanding = sum(float(row["current_amount"]) for row in loans)
    emi = sum(float(row.get("emi") or 0) for row in loans)
    ceiling = MONTHLY_INCOME * MAX_TOTAL_DEBT_MULTIPLE
    return dict(active=loans, outstanding=round(outstanding, 2), debt_cap=ceiling,
                borrowing_headroom=round(max(0, ceiling - outstanding), 2),
                monthly_emi=round(emi, 2), emi_cap=MONTHLY_INCOME * MAX_EMI_TO_INCOME,
                interest_rate=LOAN_INTEREST_RATE, term_options=LOAN_TERM_OPTIONS,
                min_amount=LOAN_MIN_AMOUNT, can_borrow_this_month=not used)


_COMPROMISE = {
    "saver": "Could we cook together at home and skip the gifts?",
    "investor": "I'd rather keep our investments growing. Could we skip the hall?",
    "earner": "I'd love to host everyone. Could we keep the dinner and reuse our outfits?",
    "anchor": "I want a cushion for emergencies. How about a simple lunch at home?",
    "teacher": "What if we ask both families to bring a dish?",
    "healthcare": "I'd like to leave something for emergencies. Could we trim the guest list?",
}


def compromise(ctx):
    if ctx["satisfaction"] < 40:
        return "I'm disappointed, but I don't want us to get into trouble over this. Can we scale it back?"
    return _COMPROMISE.get(ctx["archetype"], "Could we have a smaller gathering at home?")


def _amount(text):
    # Skip loan terms. Never turn a range, percentage or unclear figure into a quote.
    clean = re.sub(r"\b\d+\s*[- ]?(?:months?|mos?|emis?)\b", "", text, flags=re.I)
    matches = list(_MONEY.finditer(clean))
    if len(matches) != 1 or re.search(r"\d\s*[.%/-]\s*\d*|[-−]\s*\d", clean):
        return None
    amount = _money_to_int(*matches[0].groups())
    return amount if 0 < amount <= 10**9 else None


def discuss(topic, text, player, ctx, target, limits=None):
    cash = float(player["cash"])
    ask = ctx["proposal"]["ask"]
    gap = round(max(0, target - cash), 2)
    reply = {"target": target, "cash": cash}
    lines = [f"We have {rupees(cash)} in cash. " +
             (f"We're {rupees(gap)} short of {rupees(target)}." if gap else
              f"After spending {rupees(target)}, we'd have {rupees(cash-target)} left.")]
    amount = _amount(text)
    if topic in ("stocks", "compare"):
        held = float(player.get("stocks") or 0)
        if held < 1:
            lines.append("We don't have enough stock to sell. A sale would only pay out next month anyway.")
        else:
            sale = min(math.floor(held), amount or math.ceil(gap / (1-SELL_PENALTY_RATE)) or math.floor(held))
            if amount and amount > held:
                lines.append(f"We can't sell {rupees(amount)} because that's more than we own.")
            credit = round(sale * (1-SELL_PENALTY_RATE), 2)
            lines.append(f"We own {rupees(held)} in stocks. Selling {rupees(sale)} would bring in "
                         f"{rupees(credit)} after the {SELL_PENALTY_RATE:.0%} penalty, but only next month. "
                         "That won't pay for this month's function.")
            reply["sale"] = sale
    if topic in ("loan", "compare"):
        if not limits["can_borrow_this_month"]:
            lines.append("We've already borrowed this month. We can't take a second personal loan until next month.")
        elif not amount and not gap:
            lines.append("We can cover this without borrowing. I'd rather avoid another monthly payment.")
        else:
            principal = max(LOAN_MIN_AMOUNT, amount or math.ceil(gap))
            term = re.search(r"\b(\d+)\s*[- ]?(?:months?|mos?|emis?)\b", text, re.I)
            months = int(term[1]) if term else LOAN_TERM_MONTHS
            if principal > limits["borrowing_headroom"]:
                lines.append(f"Our debt limit only leaves {rupees(limits['borrowing_headroom'])} of room.")
            elif months not in LOAN_TERM_OPTIONS:
                lines.append("We can choose a 3, 6 or 12 month loan. Which term should we look at?")
            else:
                emi = _amortized_emi(principal, LOAN_INTEREST_RATE, months)
                if limits["monthly_emi"] + emi > limits["emi_cap"]:
                    lines.append(f"That puts our EMIs over {rupees(limits['emi_cap'])} a month. "
                                 "Could we borrow less or try a longer term?")
                else:
                    if (amount or gap) < LOAN_MIN_AMOUNT:
                        lines.append(f"The smallest loan is {rupees(LOAN_MIN_AMOUNT)}.")
                    lines.append(f"Borrowing {rupees(principal)} now adds an EMI of {rupees(emi)} "
                                 f"for {months} months. That's {rupees(emi*months-principal)} in interest.")
                    if principal < gap:
                        lines.append(f"We'd still be short by {rupees(gap-principal)}.")
                    else:
                        lines.append(f"That would leave {rupees(cash+principal-target)} after the function.")
                    reply["loan"] = {"amount": principal, "term": months}
    if topic in ("why", "cost"):
        lines.insert(0, f"I wanted {rupees(ask)} for food, outfits and gifts. Having both families here matters to me.")
    if topic == "shortfall":
        lines.append("Could we look at a loan, offer less or postpone? Stocks won't pay out until next month." if
                     limits["can_borrow_this_month"] else
                     "We've already borrowed this month. Could we offer less or postpone?")
    if topic == "timing":
        lines.append("If we postpone, we spend nothing on the function this month.")
    if topic == "alternatives":
        suggested = min(math.floor(cash), int(ask * .8))
        if suggested > 0:
            reply["target"] = suggested
            lines.append(f"Could we plan around {rupees(suggested)} and see what to cut?")
    if topic in ("alternatives", "why", "shortfall", "affordability", "compare"):
        lines.append(compromise(ctx))
    elif topic == "loan" and "loan" in reply:
        lines.append("Would you be comfortable carrying that payment after the celebration?")
    elif topic == "stocks" and gap:
        lines.append("Should we postpone, or work with what we have today?")
    reply["spouse_line"] = " ".join(lines)
    return reply
