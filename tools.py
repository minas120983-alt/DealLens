"""The extra tools: scenarios, buyout, look-back test, commodity prices, banks, comparing and the watchlist."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field, replace
from types import SimpleNamespace
from urllib.parse import urlencode

import pandas as pd
import streamlit as st

import charts
import data
import engine
import insight
import method
import ui
from assumptions import (FIGURES, SLIDERS, default_assumptions, discount_rate, figure_key, past_growth, slider_key,
                         with_overrides, yearly_cash_flows)
from formats import md, money_formatter, big_formatter, pct, symbol


# --------------------------------------------------------------------------
# Controls that remember their value while another tool is on screen
# --------------------------------------------------------------------------
def kept(key: str, default):
    """The user's setting, whether or not its control is on screen. An untouched one follows its default."""
    state = st.session_state
    if key in state and state[key] != state.get(f"{key}|default"):
        return state[key]
    return state.get(f"{key}|kept", default)


def kept_slider(label: str, key: str, default: float, low: float, high: float, step: float, form: str,
                help_text: str | None = None) -> float:
    start = float(min(max(default, low), high))
    st.session_state[key] = float(min(max(kept(key, start), low), high))
    st.session_state[f"{key}|default"] = start
    value = st.slider(label, low, high, step=step, key=key, format=form, help=help_text)
    if value != start:
        st.session_state[f"{key}|kept"] = value
    else:
        st.session_state.pop(f"{key}|kept", None)
    return value


# --------------------------------------------------------------------------
# Scenarios
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Scenario:
    name: str
    growth: float
    margin: float
    weight: float
    value: float


# Set relative to the base case, so they move with it.
SCENARIO_DEFAULTS = {"bear_growth": -4.0, "bear_margin": -20.0, "bear_weight": 25.0,
                     "bull_growth": 4.0, "bull_margin": 20.0, "bull_weight": 25.0}


def scenarios(ticker: str, inputs: engine.Inputs) -> list[Scenario]:
    v = {name: kept(f"{ticker}|case|{name}", default) for name, default in SCENARIO_DEFAULTS.items()}
    bear, bull = v["bear_weight"], min(v["bull_weight"], 100 - v["bear_weight"])
    out = []
    for name, points, change, weight in (("Bear", v["bear_growth"], v["bear_margin"], bear), ("Base", 0.0, 0.0, 100 - bear - bull),
                                         ("Bull", v["bull_growth"], v["bull_margin"], bull)):
        growth, margin = inputs.growth + points / 100, inputs.margin * (1 + change / 100)
        value = max(engine.value_per_share(replace(inputs, growth=growth, margin=margin)), 0.0)
        out.append(Scenario(name, growth, margin, weight / 100, value))
    return out


def scenarios_tool(v: SimpleNamespace) -> None:
    ticker, money = v.company.ticker, v.money
    top = st.container()
    columns = st.columns(2, gap="large")
    for column, case, title in ((columns[0], "bear", "Bear case"), (columns[1], "bull", "Bull case")):
        ends = (-20.0, 0.0, -60.0, 0.0) if case == "bear" else (0.0, 20.0, 0.0, 60.0)
        with column:
            ui.panel_title(title)
            kept_slider("Growth against your base case", f"{ticker}|case|{case}_growth",
                        SCENARIO_DEFAULTS[f"{case}_growth"], ends[0], ends[1], 0.5, "%+.1f points")
            kept_slider("Cash margin against your base case", f"{ticker}|case|{case}_margin",
                        SCENARIO_DEFAULTS[f"{case}_margin"], ends[2], ends[3], 1.0, "%+.0f%%")
            kept_slider("How likely", f"{ticker}|case|{case}_weight", 25.0, 0.0, 100.0 if case == "bear" else
                        max(100.0 - kept(f"{ticker}|case|bear_weight", 25.0), 1.0), 1.0, "%.0f%%")
    cases = scenarios(ticker, v.inputs)
    weighted = engine.weighted_value([c.value for c in cases], [c.weight for c in cases])
    gap = weighted / v.company.price - 1
    with top:
        ui.headline(ticker, f"Weighing all three cases, a share is worth <b>{html.escape(money(weighted))}</b>, "
                    f"<b>{abs(gap):.0%} {'above' if gap >= 0 else 'below'}</b> today's price.",
                    [(f"{c.name} case, {c.weight:.0%} likely", money(c.value),
                      f"growth {pct(c.growth)}, cash margin {pct(c.margin)}") for c in cases],
                    key="case_headline", small=True)
        st.plotly_chart(charts.scenario_bars(cases, v.company.price, money, symbol(v.company.currency)),
                        config=charts.CONFIG, theme=None, key="cases")
    st.caption("The base case is your sliders above. All three use the same discount rate, because risk already shows "
               "up in the spread between the cases. Starting points are 4 points of growth and a fifth of the margin "
               "either side. Both are estimates, so set your own.")


# --------------------------------------------------------------------------
# Buyout
# --------------------------------------------------------------------------
TARGET_RETURNS = (0.25, 0.20, 0.15)


def lbo_defaults(v: SimpleNamespace) -> dict[str, float]:
    own = v.analysis["own_ev"] or 10.0
    # Lenders rarely fund much more than 60% of the price, so cheap companies carry less debt.
    return {"premium": 30.0, "debt": round(min(5.0, own * 1.3 * 0.6) * 2) / 2,
            "exit": round(min(own, 40.0) * 2) / 2, "rate": round((v.wacc.risk_free + 0.045) * 100 * 4) / 4}


def lbo_inputs(v: SimpleNamespace) -> engine.LboInputs | None:
    """None when a buyout makes no sense: a lender, no profit, or no cash flow."""
    c = v.company
    if v.result is None or not c.ebitda or c.ebitda <= 0 or data.is_lender(c):
        return None
    d = lbo_defaults(v)
    k = {name: kept(f"{c.ticker}|lbo|{name}", default) for name, default in d.items()}
    return engine.LboInputs(
        price=c.price, premium=k["premium"] / 100, shares=c.shares,
        # International EBITDA is before rent, so the rent still owed has to count as debt here.
        net_debt=c.debt - c.cash if data.follows_ifrs(c.ticker) else v.inputs.net_debt,
        other_claims=c.other_claims, ebitda=c.ebitda, cash_flows=tuple(v.result.cash_flows[:5]),
        growth=v.inputs.growth, debt_multiple=k["debt"], interest_rate=k["rate"] / 100, tax_rate=v.wacc.tax_rate,
        exit_multiple=k["exit"])


def lbo_range(deal: engine.LboInputs | None) -> list[float] | None:
    """What a buyer could pay for returns of 25%, 20% and 15% a year."""
    if deal is None:
        return None
    prices = [engine.lbo_price_for_return(deal, target) for target in TARGET_RETURNS]
    return prices if all(prices) else None


def buyout_tool(v: SimpleNamespace) -> None:
    ticker, money, big = v.company.ticker, v.money, v.big
    if v.deal is None:
        st.info("A buyout needs positive EBITDA and cash flow, and this company doesn't show both.")
        return
    d = lbo_defaults(v)
    top = st.container()
    left, right = st.columns(2, gap="large")
    with left:
        kept_slider("Premium over today's price", f"{ticker}|lbo|premium", d["premium"], 0.0, 80.0, 1.0, "%.0f%%",
                    "What the buyer pays on top of the share price. 20% to 40% is common.")
        kept_slider("Debt used", f"{ticker}|lbo|debt", d["debt"], 0.0, 8.0, 0.5, "%.1fx EBITDA",
                    "New borrowing as a multiple of EBITDA.")
    with right:
        kept_slider("Sale multiple in year 5", f"{ticker}|lbo|exit", d["exit"], 2.0, 40.0, 0.5, "%.1fx EBITDA",
                    "Starts at the multiple the company trades on today, before any premium.")
        kept_slider("Interest rate", f"{ticker}|lbo|rate", d["rate"], 3.0, 16.0, 0.25, "%.2f%%",
                    "Starts at the government bond yield plus 4.5 points, an estimate.")
    deal = lbo_inputs(v)
    result = engine.lbo(deal)
    ceiling = engine.lbo_price_for_return(deal, 0.20)
    with top:
        if result.irr is None:
            ui.headline(ticker, "This much debt covers the whole purchase, so there is no investor money to earn a "
                        "return on. <b>Use less debt.</b>", [], key="lbo_headline", small=True)
            return
        if ceiling is None:
            verdict = "At this much debt, <b>no price</b> gives a buyer 20% a year."
        else:
            gap = ceiling / v.company.price - 1
            verdict = (f"A buyout firm wanting 20% a year could pay up to <b>{html.escape(money(ceiling))}</b> a share, "
                       f"<b>{abs(gap):.0%} {'above' if gap >= 0 else 'below'}</b> today's price.")
        ui.headline(ticker, verdict, [
            ("Return a year (IRR)", pct(result.irr) if result.irr > -1 else "Total loss",
             f"paying {money(deal.price * (1 + deal.premium))} a share"),
            ("Money back per 1 invested", f"{result.multiple_of_money:.1f}x", "after 5 years"),
            ("Debt left at sale", big(max(result.net_debt_path[-1], 0.0)), f"from {big(result.debt)} at the start"),
        ], key="lbo_headline", small=True)
        st.plotly_chart(charts.debt_paydown(result.net_debt_path, big, symbol(v.company.currency)),
                        config=charts.CONFIG, theme=None, key="paydown")
    if result.net_debt_path[-1] > result.debt:
        st.warning("Cash flow doesn't cover the interest, so the debt grows every year. Lenders would not agree to this.")
    if result.entry_value > 1e11 and v.company.currency in ("USD", "GBP", "EUR"):
        st.caption(f"At {md(big(result.entry_value))}, this is theory: no buyout fund could write the cheque.")
    rows = [("Price paid for the whole business", big(result.entry_value)),
            ("Fees (2%, an estimate)", big(result.fees)),
            ("Paid with new debt", big(result.debt)),
            ("Paid with investors' money", big(result.equity_in)),
            (f"Sale value in year 5 ({deal.exit_multiple:.1f}x EBITDA of {big(result.exit_ebitda)})",
             big(result.exit_value)),
            ("Investors receive after repaying debt", big(result.equity_out))]
    with st.expander("How the return is worked out"):
        st.table(pd.DataFrame(rows, columns=["Step", "Amount"]).set_index("Step"))
        st.caption("Existing debt is refinanced. All cash after interest repays debt. Interest is charged on each "
                   "year's opening balance. EBITDA and cash flow grow at the rate on your growth slider.")


# --------------------------------------------------------------------------
# Was the market right?
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class LookBack:
    month: str
    price: float
    implied: float
    actual_cash: float | None
    actual_revenue: float
    years: int
    start_label: str
    start_flow: float
    labels: list[str]
    flows: list[float]
    shares_assumed: bool


def look_back(v: SimpleNamespace, prices: dict[str, float]) -> LookBack | str:
    """Run the reverse DCF as it would have looked when the oldest accounts came out. A string says why not."""
    c = v.company
    usable = [y for y in c.years if None not in (y.revenue, y.operating_cash_flow, y.capex) and y.end]
    if len(usable) < 3:
        return "This needs at least 3 years of accounts, and Yahoo doesn't have them for this company."
    first, last = usable[0], usable[-1]
    if first.debt is None or first.cash is None:
        return "Yahoo has no balance sheet for the starting year, so the old price can't be tested."
    month = data.months_after(first.end, 3)    # accounts usually come out within 3 months
    price = prices.get(month)
    if not price:
        return f"Yahoo has no share price for {month}, when the first accounts came out."
    _, flows, revenues = yearly_cash_flows(c, st.session_state.get(f"{c.ticker}|sbc", False))
    if flows[0] <= 0:
        return f"Cash flow was negative in {first.label}, so the price then can't be turned into a growth rate."
    ratio = first.shares_ratio
    assumed = ratio is None or not 0.5 < ratio < 2     # a split, or no count: use today's
    then = replace(v.inputs, revenue=first.revenue, margin=flows[0] / revenues[0], net_debt=first.debt - min(first.leases, 0.9 * first.debt) - first.cash,
                   shares=c.shares * (1.0 if assumed else ratio))
    implied = engine.implied_growth(price, then)
    if implied is None:
        return "No growth rate explains the old share price, so there is nothing to test."
    years = int(last.end[:4]) - int(first.end[:4])
    return LookBack(month, price, implied, engine.cagr(flows[0], flows[-1], years),
                    engine.cagr(first.revenue, last.revenue, years) or 0.0, years, first.label, flows[0],
                    [y.label for y in usable], flows, assumed)


def look_back_tool(v: SimpleNamespace) -> None:
    ticker, money = v.company.ticker, v.money
    try:
        with st.spinner("Loading old share prices…"):
            prices = data.monthly_prices(ticker)
    except data.DataError as error:
        st.warning(md(f"Couldn't load old share prices. {error}"))
        return
    found = look_back(v, prices)
    if isinstance(found, str):
        st.info(found)
        return
    when = pd.Timestamp(found.month + "-01").strftime("%B %Y")
    actual = found.actual_cash
    outcome = "It ended up negative" if actual is None else f"It grew {pct(actual)}" if actual >= 0 else \
        f"It shrank {pct(abs(actual))}"
    if actual is None or actual < found.implied - 0.02:
        verdict = "the market was <b>too hopeful</b>"
    elif actual > found.implied + 0.02:
        verdict = "the market was <b>too gloomy</b>"
    else:
        verdict = "the market was <b>about right</b>"
    expected = f"growing {pct(found.implied)}" if found.implied >= 0 else f"shrinking {pct(abs(found.implied))}"
    change = v.company.price / found.price - 1
    ui.headline(ticker, f"In {when}, at {html.escape(money(found.price))}, the price assumed cash flow {expected} a year. "
                f"{outcome}{' a year' if actual is not None else ''}: {verdict}.", [
                    ("Growth the price assumed", pct(found.implied), "a year"),
                    ("Cash flow growth since", "n/a" if actual is None else pct(actual),
                     f"a year over {found.years} years"),
                    ("Share price since", f"{'+' if change >= 0 else '−'}{abs(change):.0%}",
                     f"from {money(found.price)} to {money(v.company.price)}")],
                key="back_headline", small=True)
    st.plotly_chart(charts.look_back(found, v.big, symbol(v.company.currency)), config=charts.CONFIG, theme=None,
                    key="lookback")
    st.caption(f"Revenue grew {pct(found.actual_revenue)} a year over the same time. The old price is run through the "
               "same model with that year's accounts and your discount rate and long-run growth from today, so rate "
               "changes since are not captured." +
               (" Today's share count is used, because the old one is missing or was split." if found.shares_assumed
                else "") + f" One company over {found.years} years is an example, not proof.")
    if st.button("See how 128 companies did", key="see_study", icon=":material/query_stats:"):
        go(view="study")
        st.rerun()


# --------------------------------------------------------------------------
# Commodity price
# --------------------------------------------------------------------------
def commodity_tool(v: SimpleNamespace) -> None:
    c, money = v.company, v.money
    item = data.commodity_for(c)
    word = item.name if item.name.startswith("Brent") else item.name.lower()
    try:
        with st.spinner(f"Loading {word} prices…"):
            prices = data.monthly_prices(item.symbol)
    except data.DataError as error:
        st.warning(md(f"Couldn't load {word} prices. {error}"))
        return
    covered = set()
    for y in c.years[-4:]:
        if y.end:
            covered |= {data.months_after(y.end, -n) for n in range(12)}
    past = [price for month, price in prices.items() if month in covered]
    if len(past) < 12:
        st.info(f"Not enough {word} price history to compare with the accounts.")
        return
    average, today = sum(past) / len(past), prices[max(prices)]
    usd = money_formatter("USD")
    top = st.container()
    left, right = st.columns(2, gap="large")
    step = 1.0 if average > 20 else 0.05
    low, high = round(average * 0.4 / step) * step, round(average * 1.8 / step) * step
    with left:
        price = kept_slider(f"{item.name}, dollars {item.unit}", f"{c.ticker}|commodity|price",
                            round(average / step) * step, low, high, step, "$%.0f" if step == 1 else "$%.2f",
                            "Starts at the average over the years your cash margin comes from.")
    with right:
        effect = kept_slider("Cash flow change for a 10% price move", f"{c.ticker}|commodity|effect",
                             item.elasticity * 10, 2.0, 40.0, 1.0, "%.0f%%",
                             "An estimate. Producers with high costs move more.") / 10
    new = replace(v.inputs, margin=engine.margin_at_commodity_price(v.inputs.margin, price, average, effect))
    value = engine.value_per_share(new)
    implied = engine.implied_commodity_price(v.inputs.margin, engine.breakeven_margin(c.price, v.inputs), average, effect)
    with top:
        if implied is None:
            verdict = f"No {word} price explains today's share price on your other assumptions."
        else:
            verdict = (f"On your other assumptions, <b>{html.escape(money(c.price))}</b> a share assumes "
                       f"{word} at about <b>{html.escape(usd(implied))}</b> {item.unit} for good.")
        ui.headline(c.ticker, verdict, [
            (f"Value at {usd(price)} {item.unit}", money(max(value, 0.0)),
             f"{abs(value / c.price - 1):.0%} {'above' if value >= c.price else 'below'} today's price"),
            (f"{item.name} today", usd(today), item.unit),
            ("Average behind your margin", usd(average), f"over {len(past)} months")], key="commodity_headline", small=True)
        st.plotly_chart(charts.commodity_curve(v.inputs, average, effect, price, today, c.price, money, usd, item.name,
                                               low, high, symbol(c.currency)), config=charts.CONFIG, theme=None,
                        key="commodity")
    st.caption("The link between the commodity and cash flow is an estimate, the same up and down. It ignores hedging, "
               "refining and other businesses, so treat this as a direction, not a forecast.")


# --------------------------------------------------------------------------
# Banks and insurers
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class BankValue:
    book_per_share: float
    price_to_book: float
    roe: float
    cost_of_equity: float
    growth: float
    value: float
    low: float
    high: float
    implied_roe: float
    actual_roe: float


def bank_defaults(company: data.Company, wacc: engine.Wacc) -> dict[str, float]:
    return {"roe": round(engine.clamp(company.net_income / company.book_equity * 100, 0.0, 40.0), 1),
            "coe": round(wacc.cost_of_equity * 100, 1), "g": 2.0}


def bank_value(company: data.Company, wacc: engine.Wacc) -> BankValue | None:
    if not data.is_lender(company) or not company.book_equity or company.book_equity <= 0 \
            or company.net_income is None or not company.shares:
        return None
    k = {name: kept(f"{company.ticker}|bank|{name}", default) / 100
         for name, default in bank_defaults(company, wacc).items()}
    growth = min(k["g"], k["coe"] - 0.02)
    book = company.book_equity / company.shares

    def worth(cost):
        return max(book * engine.justified_price_to_book(k["roe"], cost, growth), 0.0)

    ratio = company.price / book
    return BankValue(book, ratio, k["roe"], k["coe"], growth, worth(k["coe"]), worth(k["coe"] + 0.01),
                     worth(k["coe"] - 0.01), engine.implied_roe(ratio, k["coe"], growth),
                     company.net_income / company.book_equity)


def bank_controls(company: data.Company, wacc: engine.Wacc) -> None:
    d = bank_defaults(company, wacc)
    kept_slider("Return on equity", f"{company.ticker}|bank|roe", d["roe"], 0.0, 40.0, 0.1, "%.1f%%",
                "Yearly profit as a share of shareholders' money. Starts at the last 12 months.")
    kept_slider("Cost of equity", f"{company.ticker}|bank|coe", d["coe"], 5.0, 18.0, 0.1, "%.1f%%",
                "The yearly return shareholders need, from beta and the bond yield.")
    kept_slider("Long-run growth", f"{company.ticker}|bank|g", d["g"], 0.0, 4.0, 0.1, "%.1f%%", "Growth for ever.")


# --------------------------------------------------------------------------
# Valued against similar companies: the one thing to argue about is the multiple
# --------------------------------------------------------------------------
def multiple_in_use(company: data.Company, choice) -> float:
    return kept(f"{company.ticker}|multiple|{choice.key}", choice.multiple)


def multiple_control(company: data.Company, choice) -> None:
    start, n = choice.multiple, method.places(choice.key)
    kept_slider(f"{method.RATIOS[choice.key][0]} it deserves", f"{company.ticker}|multiple|{choice.key}", start,
                0.0, round(max(start * 2.5, 1.0), 1), 0.1 if n == 1 else 0.01, f"%.{n}fx",
                "Starts at the middle of similar companies. Move it up if this one is better than them, down if worse.")


# --------------------------------------------------------------------------
# Sharing: the whole view in one link
# --------------------------------------------------------------------------
LINK_NAMES = {"growth": "g", "margin": "m", "wacc": "r", "terminal": "lt"}


def link_params(v: SimpleNamespace, raw: data.Company) -> dict[str, str]:
    ticker = raw.ticker
    out = {"t": ticker}
    if v.inputs is not None:
        out |= {short: f"{st.session_state.get(slider_key(ticker, name), 0):g}" for name, short in LINK_NAMES.items()}
        if st.session_state.get(f"{ticker}|fade", 5) != 5:
            out["fade"] = str(st.session_state[f"{ticker}|fade"])
        if st.session_state.get(f"{ticker}|sbc"):
            out["sbc"] = "1"
    for name in FIGURES:
        key = figure_key(ticker, name)
        typed = st.session_state.get(key)
        if typed is not None and typed != st.session_state.get(f"{key}|seed"):
            out[f"x_{name}"] = f"{typed:.10g}"
    if v.choice.key != v.choice.best:
        out["by"] = v.choice.key
    note = insight.saved_note(ticker).strip()
    if note:
        out["n"] = note
    if st.session_state.get(f"{ticker}|peers|edited"):
        out["p"] = ",".join(st.session_state.get(f"{ticker}|peers", []))
    return out


def read_link(ticker: str) -> None:
    """Apply the settings in a shared link once, before any control is drawn."""
    flag = f"{ticker}|linkread"
    if st.session_state.get(flag):
        return
    st.session_state[flag] = True
    if st.query_params.get("by") in method.NAMES:
        st.session_state[f"{ticker}|method"] = st.query_params["by"]
    limits = {"growth": (-10, 60), "margin": (0, 100), "wacc": (3, 30), "terminal": (0, 4)}

    def number(name):
        try:
            value = float(st.query_params.get(name, ""))
        except ValueError:
            return None
        return value if abs(value) < 1e15 else None

    for name, short in LINK_NAMES.items():
        value = number(short)
        if value is not None:
            low, high = limits[name]
            st.session_state[slider_key(ticker, name)] = float(min(max(value, low), high))
    fade = number("fade")
    if fade is not None and 0 <= fade <= 5:
        st.session_state[f"{ticker}|fade"] = int(fade)
    if st.query_params.get("sbc") == "1":
        st.session_state[f"{ticker}|sbc"] = True
    if st.query_params.get("n"):
        st.session_state[f"{ticker}|note"] = st.query_params["n"][:insight.NOTE_LIMIT]
    for name in FIGURES:
        value = number(f"x_{name}")
        if value is not None:
            st.session_state[figure_key(ticker, name)] = value
    if st.query_params.get("p"):
        tickers = [t for t in st.query_params["p"].upper().split(",") if VALID.fullmatch(t)][:10]
        if tickers:
            st.session_state[f"{ticker}|peers"] = tickers
            st.session_state[f"{ticker}|peers|edited"] = True


def go(**params: str) -> None:
    """Change page in one step, so the browser's Back button returns to the last one."""
    watch = st.query_params.get("w")            # the watchlist travels with you
    st.query_params.from_dict(({"w": watch} if watch else {}) | params)


# --------------------------------------------------------------------------
# One line per company, for comparing and the watchlist
# --------------------------------------------------------------------------
VALID = re.compile(r"[A-Z0-9.\-=^&]{1,20}")


@dataclass
class Snapshot:
    ticker: str
    name: str
    price: str
    value: str = "n/a"
    gap: float | None = None
    implied: float | None = None
    past: float | None = None
    growth: float | None = None
    margin: float | None = None
    wacc: float | None = None
    ev_ebitda: float | None = None
    pe: float | None = None
    market_cap: str = "n/a"
    reason: str = ""

    @property
    def stretch(self) -> float | None:
        """How far the growth in the price runs ahead of past growth."""
        return None if self.implied is None or self.past is None else self.implied - self.past


def snapshot(raw: data.Company) -> Snapshot:
    company = with_overrides(raw)
    money, big = money_formatter(company.currency), big_formatter(company.currency)
    past, _ = past_growth(company)
    out = Snapshot(company.ticker, company.name, "n/a" if company.price is None else money(company.price),
                   past=past, market_cap=big(company.market_cap),
                   pe=engine.multiple(company.market_cap, company.net_income))
    if data.dcf_block_reason(company):
        out.reason = "Bank, insurer or property trust: no cash flow value"
        return out
    if None in (company.price, company.shares, company.revenue, company.debt, company.cash):
        out.reason = "Yahoo is missing some figures"
        return out
    out.ev_ebitda = engine.multiple(company.market_cap + company.debt - company.cash + company.other_claims, company.ebitda)
    net_debt = data.debt_without_leases(company) - company.cash
    if method.preferred(company)[0][0] != "cash":
        out.reason = "Better valued against similar companies"
    defaults = default_assumptions(company, st.session_state.get(f"{company.ticker}|sbc", False))
    s = {name: st.session_state.get(slider_key(company.ticker, name), defaults[name]) for name in SLIDERS}
    if s["margin"] <= 0:
        out.reason = "Cash flow has not been positive"
        return out
    inputs = engine.Inputs(company.revenue, s["margin"] / 100, s["growth"] / 100, s["wacc"] / 100,
                           min(s["terminal"], s["wacc"] - 1) / 100, net_debt, company.shares, company.other_claims,
                           fade_years=st.session_state.get(f"{company.ticker}|fade", 5))
    worth = engine.value_per_share(inputs)
    out.value, out.gap = money(max(worth, 0.0)), worth / company.price - 1
    out.implied = engine.implied_growth(company.price, inputs)
    out.growth, out.margin, out.wacc = inputs.growth, inputs.margin, inputs.wacc
    if out.implied is None:
        out.reason = "No growth rate explains the price"
    return out


def load_snapshots(tickers: list[str]) -> tuple[list[Snapshot], list[str]]:
    found, problems = [], []
    for ticker in tickers:
        try:
            with st.spinner(f"Loading {ticker}…"):
                company = data.demo_company() if ticker == data.DEMO_TICKER else data.load_company(ticker)
            found.append(snapshot(company))
        except data.RateLimited as error:
            problems.append(str(error))
            break
        except data.DataError as error:
            problems.append(f"{ticker}: {error}")
        except Exception:
            problems.append(f"{ticker}: something in the data couldn't be read.")
    return found, problems


def resolve(text: str) -> str | None:
    """A company name or ticker typed by the user, as a ticker."""
    text = text.strip()
    if not text:
        return None
    if text.upper() in ("DEMO", "MADE-UP DEMO"):
        return data.DEMO_TICKER
    try:
        matches = data.search(text)
    except data.DataError:
        matches = []
    if matches:
        return matches[0]["ticker"]
    return text.upper() if VALID.fullmatch(text.upper()) else None


def tickers_in(name: str, limit: int) -> list[str]:
    raw = st.query_params.get(name, "").upper().split(",")
    return list(dict.fromkeys(t for t in raw if VALID.fullmatch(t)))[:limit]


# ---- compare ----------------------------------------------------------------
def _change_side(index: int) -> None:
    ticker = resolve(st.session_state.get(f"side{index}", ""))
    pair = (tickers_in("compare", 2) + ["", ""])[:2]
    if ticker:
        pair[index] = ticker
    st.query_params["compare"] = ",".join(t for t in pair if t)
    st.session_state[f"side{index}"] = ""


def _swap_in(ticker: str) -> None:
    go(t=ticker)


def compare_page() -> None:
    ui.page_title("Compare two companies", "Which share price asks for more?")
    pair = tickers_in("compare", 2)
    columns = st.columns(2, gap="medium")
    for index, column in enumerate(columns):
        shown = pair[index] if index < len(pair) else ""
        column.text_input(f"{'First' if index == 0 else 'Second'} company" + (f": {shown}" if shown else ""),
                          key=f"side{index}", on_change=_change_side, args=(index,),
                          placeholder="Name or ticker, then Enter")
    if len(pair) < 2:
        st.info("Type two companies to see them side by side, for example Tesco and Sainsbury's.")
        return
    found, problems = load_snapshots(pair)
    for problem in problems:
        st.warning(md(problem))
    if len(found) < 2:
        return
    a, b = found
    if a.implied is not None and b.implied is not None:
        more, less = (a, b) if a.implied >= b.implied else (b, a)
        sentence = (f"<b>{html.escape(more.name)}</b> has the higher bar: its price needs cash flow to "
                    f"{'grow' if more.implied >= 0 else 'shrink only'} <b>{pct(abs(more.implied))}</b> a year, against "
                    f"{'growth of' if less.implied >= 0 else 'shrinkage of'} <b>{pct(abs(less.implied))}</b> for "
                    f"{html.escape(less.name)}.")
    else:
        blocked = a if a.implied is None else b
        sentence = f"{html.escape(blocked.name)} has no cash flow comparison. {html.escape(blocked.reason)}."
    ui.headline(f"{a.ticker}{b.ticker}", sentence, [], key="compare_headline")
    with st.container(key="comparepanel"):
        if any(s.implied is not None for s in found):
            ui.panel_title("Growth the price assumes, against past revenue growth")
            st.plotly_chart(charts.growth_gap(found), config=charts.CONFIG, theme=None, key="gap")

        def x(value):
            return "n/a" if value is None else f"{value:.1f}x"

        def p(value):
            return "n/a" if value is None else pct(value)

        table = {"Measure": ["Share price", "Market value", "Growth the price assumes", "Revenue growth, last 3 years",
                             "Cash flow value per share", "Value against price", "Cash margin", "Discount rate",
                             "EV/EBITDA", "P/E"]}
        for s in found:
            gap = "n/a" if s.gap is None else f"{abs(s.gap):.0%} {'above' if s.gap >= 0 else 'below'}"
            table[s.ticker if a.name == b.name else s.name] = [s.price, s.market_cap, p(s.implied), p(s.past), s.value, gap, p(s.margin), p(s.wacc),
                             x(s.ev_ebitda), x(s.pe)]
        st.table(pd.DataFrame(table).set_index("Measure"))
    for column, s in zip(st.columns(2), found):
        column.button(f"Open {s.name}", key=f"open|{s.ticker}", on_click=_swap_in, args=(s.ticker,), width="stretch")
    st.caption("Both use DealLens's starting assumptions, or your sliders if you have already moved them.")


# ---- watchlist --------------------------------------------------------------
WATCH_LIMIT = 12


def watched() -> list[str]:
    return tickers_in("w", WATCH_LIMIT)


def toggle_watch(ticker: str) -> None:
    current = watched()
    current = [t for t in current if t != ticker] if ticker in current else current + [ticker]
    if current:
        st.query_params["w"] = ",".join(current[:WATCH_LIMIT])
    elif "w" in st.query_params:
        del st.query_params["w"]


def _add_watch() -> None:
    ticker = resolve(st.session_state.get("watch_add", ""))
    st.session_state["watch_add"] = ""
    if ticker and ticker not in watched():
        toggle_watch(ticker)


def watchlist_page() -> None:
    ui.page_title("Watchlist", "Ranked by how much more growth the price assumes than the company has delivered.")
    st.text_input("Add a company", key="watch_add", on_change=_add_watch, placeholder="Name or ticker, then Enter")
    tickers = watched()
    if not tickers:
        st.info("Nothing here yet. Add a company above, or press “Add to watchlist” on any company page.")
        return
    found, problems = load_snapshots(tickers)
    for problem in problems:
        st.warning(md(problem))
    if not found:
        return
    ranked = sorted((s for s in found if s.stretch is not None), key=lambda s: s.stretch, reverse=True)
    rest = [s for s in found if s.stretch is None]
    with st.container(key="watchpanel"):
        if ranked:
            ui.panel_title("Growth the price assumes, against past revenue growth")
            st.plotly_chart(charts.growth_gap(ranked), config=charts.CONFIG, theme=None, key="watchgap")
        rows = [{"Company": s.name, "Price": s.price, "Price assumes": "n/a" if s.implied is None else pct(s.implied),
                 "Past growth": "n/a" if s.past is None else pct(s.past), "Cash flow value": s.value,
                 "Note": s.reason} for s in ranked + rest]
        frame = pd.DataFrame(rows)
        if frame["Note"].eq("").all():
            frame = frame.drop(columns="Note")
        st.dataframe(frame, hide_index=True)
    choice = st.pills("Open a company", [s.ticker for s in ranked + rest], key="watch_open",
                      format_func=lambda t: next(s.name for s in found if s.ticker == t))
    if choice:
        _swap_in(choice)
        st.session_state.pop("watch_open", None)
        st.rerun()
    st.multiselect("On your list (remove any)", tickers, default=tickers, key="watch_keep|" + ",".join(tickers),
                   on_change=_keep_only, args=("watch_keep|" + ",".join(tickers),))
    st.caption("The list lives in this page's web address, not on a server. Bookmark the page to keep it.")


def _keep_only(key: str) -> None:
    kept_now = [t for t in watched() if t in st.session_state[key]]
    if kept_now:
        st.query_params["w"] = ",".join(kept_now)
    else:
        del st.query_params["w"]


def link_text(params: dict[str, str]) -> str:
    return urlencode(params)
