"""Which way of valuing a company suits it best, and why. Plain rules, so every choice can be explained."""
from __future__ import annotations

import html
from dataclasses import dataclass
from types import SimpleNamespace

import streamlit as st

import data
import engine
import ui
from assumptions import yearly_cash_flows
from formats import md

NAMES = {"cash": "Future cash flows", "roe": "Return on shareholders' money", "ebitda": "Similar companies, by EBITDA",
         "earnings": "Similar companies, by net profit", "sales": "Similar companies, by sales",
         "assets": "Value of its assets"}
RATIOS = {"ebitda": ("EV/EBITDA", "its yearly EBITDA (profit before interest, tax and depreciation)"),
          "earnings": ("P/E", "its yearly net profit"), "sales": ("EV/sales", "its yearly sales"),
          "assets": ("P/B", "its net assets")}
HEAVY = 0.75          # spending above this share of operating cash leaves too little to forecast
FAR_APART = 2.0       # methods this many times apart deserve a warning


@dataclass(frozen=True)
class Choice:
    key: str                                  # the method in use
    best: str                                 # the method the rules pick
    why: str                                  # why the rules picked it
    values: dict                              # method: (low, middle, high) per share, or None if not worked out
    multiple: float | None = None             # similar companies' middle ratio, when that is the method


def is_property(company: data.Company) -> bool:
    return "reit" in company.industry.lower() or "real estate" in f"{company.sector} {company.industry}".lower()


def spending(company: data.Company) -> float | None:
    """Portion of operating cash flow spent on equipment and buildings, last 4 years."""
    rows = [(y.operating_cash_flow, y.capex) for y in company.years[-4:]
            if y.operating_cash_flow is not None and y.capex is not None]
    cash = sum(a for a, _ in rows)
    return sum(b for _, b in rows) / cash if rows and cash > 0 else None


def preferred(company: data.Company, subtract_pay: bool = False) -> tuple[list[str], str]:
    """(methods in order of preference, why the first one fits). Needs no peers, so it is known early."""
    name, industry = data._search_name(company.name.split(" (")[0]), company.industry.lower()
    if data.is_lender(company):
        insurer = "insurance" in industry
        return (["assets"] if insurer else []) + ["roe", "earnings"], (
            f"{name} is an insurer. It holds customers' premiums until it pays claims, so its cash flow isn't really its "
            "own, and one year's profit jumps with the markets. What is left after the claims it has promised to pay, its "
            "net assets, compares better." if insurer else
            f"{name} makes its money by lending or investing, so debt and cash flow don't mean what they mean elsewhere. "
            "What matters is the return it earns on shareholders' money.")
    if is_property(company):
        if data.follows_ifrs(company.ticker):
            return ["assets", "ebitda", "earnings"], (
                f"{name} owns property, and the property is what you are buying. Its accounts show it at today's value, "
                "so its assets are the best guide.")
        return ["ebitda", "earnings"], (
            f"{name} owns property, but US accounts show it at the old purchase price, so its assets would mislead. "
            "Its yearly profit before interest, tax and depreciation compares better.")
    _, flows, _ = yearly_cash_flows(company, subtract_pay)
    flows, spent = flows[-4:], spending(company)
    if company.ebitda is not None and company.ebitda <= 0:
        return ["sales", "cash"], (f"{name} is losing money before interest, tax and depreciation, so there is no profit "
                                   "or spare cash to value. Its sales can still be compared.")
    rest = ["ebitda", "earnings", "cash"]
    if "telecom" in industry:
        return rest, (f"{name} runs phone and internet networks. It carries a lot of debt and must keep spending, so a "
                      "small change in its cash flow swings the value wildly. Similar companies are a steadier guide.")
    if "utilities" in industry:
        share = f" It spent {spent:.0%} of the cash it earned on them." if spent else ""
        return rest, (f"{name} runs pipes, wires or power stations.{share} Spare cash says little about a company that is "
                      "always building, so similar companies are a better guide.")
    if flows and sum(flows) <= 0:
        return rest, (f"{name} has spent more cash than it earned over the last {len(flows)} years, so there is no spare "
                      "cash to forecast. It does make a profit, and that can be compared.")
    if spent is not None and spent > HEAVY:
        return rest, (f"{name} spends {spent:.0%} of the cash it earns on equipment and buildings. Little is left over, "
                      "so small changes swing a cash flow valuation. Similar companies are a steadier guide.")
    good, item = sum(f > 0 for f in flows), data.commodity_for(company)
    kept = f"{name} spends {spent:.0%} of the cash it earns on upkeep and growth, and keeps the rest. " if spent is not None \
        else f"{name} should make spare cash. "
    steady = "" if not flows else f"It had cash left over in each of the last {len(flows)} years, so you can forecast that cash directly." \
        if good == len(flows) else f"It had cash left over in {good} of the last {len(flows)} years, so treat the forecast with care."
    moves = "" if not item else (f" Its cash rises and falls with the price of {item.name if item.name.startswith('Brent') else item.name.lower()}, "
                                 "so test that under Go further.")
    return ["cash", "ebitda", "earnings", "sales"], kept + steady + moves


WHY_NOT = {
    "cash": "Too jumpy for this company: small changes in spending, debt or growth swing the answer.",
    "roe": "It fits banks, where money is the raw material.",
    "ebitda": "A useful check, but it copies the market's mood. If every similar company is overpriced, this one looks fine.",
    "earnings": "One year's profit can be bent by one-off costs, debt and tax.",
    "sales": "It ignores whether the sales make any money.",
    "assets": "It only fits companies whose worth is mostly what they own.",
}


def places(key: str) -> int:
    """Decimals worth showing: 0.68 and 0.72 times assets are different answers, 8.04 and 8.06 times profit aren't."""
    return 2 if key in ("sales", "assets") else 1


def per_share(company: data.Company, key: str, ratio: float) -> float | None:
    c = company
    if not c.shares:
        return None
    if key in ("ebitda", "sales"):
        base = c.ebitda if key == "ebitda" else c.revenue
        if base is None or base <= 0 or None in (c.debt, c.cash):
            return None
        return engine.price_from_ev_ebitda(ratio, base, c.debt - c.cash, c.other_claims, c.shares)
    base = c.net_income if key == "earnings" else c.book_equity
    return None if not base or base <= 0 else ratio * base / c.shares


def own_ratio(company: data.Company, key: str) -> float | None:
    c = company
    if key in ("ebitda", "sales"):
        if None in (c.market_cap, c.debt, c.cash):
            return None
        return engine.multiple(c.market_cap + c.debt - c.cash + c.other_claims, c.ebitda if key == "ebitda" else c.revenue)
    return engine.multiple(c.market_cap, c.net_income if key == "earnings" else c.book_equity)


def peer_ratios(peers: list[data.Peer], key: str) -> engine.PeerStats | None:
    pairs = {"ebitda": lambda p: (p.enterprise_value, p.ebitda), "earnings": lambda p: (p.market_cap, p.net_income),
             "sales": lambda p: (p.enterprise_value, p.revenue), "assets": lambda p: (p.market_cap, p.book_equity)}[key]
    cap = {"ebitda": engine.EV_EBITDA_CAP, "earnings": engine.PE_CAP, "sales": 40.0, "assets": 30.0}[key]
    return engine.peer_stats([engine.multiple(*pairs(p)) for p in peers], cap)


def choose(v: SimpleNamespace, peers: list[data.Peer], dcf_on: bool, subtract_pay: bool = False) -> Choice:
    order, why = preferred(v.company, subtract_pay)
    values, middles = {}, {}
    if dcf_on:
        values["cash"] = None
        if v.result is not None and v.result.value_per_share > 0:
            low, high = engine.dcf_range(v.inputs)
            values["cash"] = (low, v.result.value_per_share, high)
    if v.bank is not None:
        values["roe"] = (v.bank.low, v.bank.value, v.bank.high)
    for key in ("ebitda", "earnings") + tuple(k for k in ("sales", "assets") if k in order[:1]):
        if key == "ebitda" and data.is_lender(v.company):
            continue
        stats = peer_ratios(peers, key)
        if stats is None:
            continue
        middle = round(stats.median, places(key))      # what the slider can show, so every figure agrees
        found = [per_share(v.company, key, r) for r in (stats.p25, middle, stats.p75)]
        if None not in found and found[1] > 0:
            values[key], middles[key] = tuple(found), middle
    usable = [k for k in order if values.get(k)] or [k for k in order if k in values] or list(values) or ["cash"]
    best = usable[0]
    if best != order[0]:
        reason = "there aren't 3 similar companies with usable figures" if order[0] in RATIOS else "its figures are missing"
        why = f"{NAMES[order[0]]} would suit it best, but {reason}. This is the next best way."
    picked = st.session_state.get(f"{v.company.ticker}|method")
    key = picked if picked in values else best
    return Choice(key, best, why, values, middles.get(key))


def warning(choice: Choice, price: float, money) -> str:
    """Said only when the answer is hard to believe. Empty otherwise."""
    lead = choice.values.get(choice.key)
    if not lead:
        return ""
    value = lead[1]
    checks = [choice.values[k][1] for k in ("ebitda", "earnings") if k != choice.key and choice.values.get(k)]
    if value > FAR_APART * price:
        return (f"**Be careful with this one.** This value is {value / price:.1f} times today's price. That usually means "
                "the figures don't suit the company, not that it is a bargain.")
    if choice.key in RATIOS and value * FAR_APART < price:
        return ("**Be careful with this one.** This value is less than half today's price. Either last year was unusual, or "
                "buyers expect this company to do far better than the ones it is compared with.")
    if choice.key == "cash" and checks and (value > FAR_APART * max(checks) or value * FAR_APART < min(checks)):
        other = sum(checks) / len(checks)
        return (f"**The methods disagree.** Future cash flows say {money(value)} a share, but similar companies say about "
                f"{money(other)}. Look at the growth and cash margin before you trust either.")
    return ""


def first_words(company: data.Company, subtract_pay: bool) -> None:
    """Why the method fits, which is known before the similar companies arrive."""
    order, why = preferred(company, subtract_pay)
    name = NAMES[order[0]]
    st.html(f'<div class="method"><b>Valued by: {html.escape(name[0].lower() + name[1:])}</b><p>{html.escape(why)}</p></div>')


def panel(v: SimpleNamespace, choice: Choice) -> None:
    """Names the method, says why it fits, and why each other one comes second."""
    ticker, money = v.company.ticker, v.money
    with st.container(key="methodpanel"):
        if not any(choice.values.values()) and "cash" not in choice.values:
            st.html('<div class="method"><b>Not valued yet</b><p>This company is best compared with similar ones, and there '
                    "aren't 3 with usable figures. Add some under The numbers and a value will appear.</p></div>")
            return
        st.html(f'<div class="method"><b>Valued by: {html.escape(NAMES[choice.best][0].lower() + NAMES[choice.best][1:])}</b>'
                f'<p>{html.escape(choice.why)}</p></div>')
        if choice.key != choice.best:
            st.caption(f"You switched to {NAMES[choice.key][0].lower() + NAMES[choice.key][1:]}.")
        said = warning(choice, v.company.price, money)
        if said:
            st.warning(md(said))
        keys = [k for k in NAMES if k in choice.values]
        if len(keys) > 1:
            with st.expander("Why not another method?"):
                rows = "".join(
                    f"<tr><td>{html.escape(NAMES[k])}</td>"
                    f"<td>{html.escape(money(choice.values[k][1])) if choice.values[k] else 'no answer'}</td>"
                    f"<td>{html.escape(WHY_NOT[k])}</td></tr>" for k in keys if k != choice.best)
                st.html(f'<table class="tries"><tr><th>Method</th><th>A share is worth</th><th>Why it comes second</th></tr>{rows}</table>')
                if st.session_state.get(f"{ticker}|method") not in keys:
                    st.session_state.pop(f"{ticker}|method", None)
                st.pills("Use this method instead", keys, format_func=NAMES.get, key=f"{ticker}|method", default=choice.key)


def headline(v: SimpleNamespace, choice: Choice) -> None:
    """For companies valued against others: what the price pays, and what others fetch."""
    c, money = v.company, v.money
    ratio, base = RATIOS[choice.key]
    own, (low, value, high) = own_ratio(c, choice.key), choice.values[choice.key]
    n = places(choice.key)
    mine = round(v.multiple, n) != round(choice.multiple, n)
    if mine:
        value = max(per_share(c, choice.key, v.multiple) or 0.0, 0.0)
    gap = value / c.price - 1
    shown = f"<b>{html.escape(money(c.price))}</b>"
    start = f"At {shown}, you pay <b>{own:.{n}f} times</b> {base}. " if own else f"The shares cost {shown}. "
    ui.headline(c.ticker, start + f"Similar companies sell for <b>{choice.multiple:.{n}f} times</b>"
                f"{f'. You think {v.multiple:.{n}f} times is fair' if mine else ''}, which would make a share worth <b>{html.escape(money(value))}</b>.", [
                    ("Value per share", money(value), f"{abs(gap):.0%} {'above' if gap >= 0 else 'below'} today's price"),
                    ("Likely range", f"{money(low)} to {money(high)}", "middle half of similar companies"),
                    (f"{ratio}, this company", "n/a" if own is None else f"{own:.{n}f}x", f"similar companies: {choice.multiple:.{n}f}x")])
