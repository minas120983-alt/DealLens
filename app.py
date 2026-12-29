"""DealLens: what is today's share price betting on?  Screen flow only; the look lives in ui.py."""
from __future__ import annotations

import html
import re
from dataclasses import replace

import pandas as pd
import streamlit as st

import charts
import data
import engine
import ui

st.set_page_config(
    page_title="DealLens", layout="wide",
    page_icon='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><circle cx="14" cy="14" r="9" '
              'fill="none" stroke="#3f7fd0" stroke-width="4"/><path d="M21 21l8 8" stroke="#9cc7dd" '
              'stroke-width="4" stroke-linecap="round"/></svg>')

SYMBOLS = {"USD": "$", "GBP": "£", "EUR": "€", "JPY": "¥", "INR": "₹", "HKD": "HK$", "CAD": "C$",
           "AUD": "A$", "ILS": "₪", "ZAR": "R", "CHF": "CHF ", "SEK": "SEK ", "KWD": "KD "}

EXAMPLES = {"Tesco": "TSCO.L", "Apple": "AAPL", "Shell": "SHEL.L", "Microsoft": "MSFT",
            "HSBC": "HSBA.L", "Made-up demo": data.DEMO_TICKER}

ui.page_style()


# --------------------------------------------------------------------------
# Formatting
# --------------------------------------------------------------------------
def symbol(currency: str) -> str:
    return SYMBOLS.get(currency, f"{currency} ")


def money_formatter(currency: str):
    sym = symbol(currency)

    def money(value: float) -> str:
        sign = "−" if value < 0 else ""
        value = abs(value)
        return f"{sign}{sym}{value:,.0f}" if value >= 1000 else f"{sign}{sym}{value:,.2f}"

    return money


def big_formatter(currency: str):
    sym = symbol(currency)

    def big(value: float | None) -> str:
        if value is None:
            return "n/a"
        sign = "−" if value < 0 else ""
        value = abs(value)
        for size, suffix in ((1e12, "tn"), (1e9, "bn"), (1e6, "m")):
            if value >= size:
                return f"{sign}{sym}{value / size:,.1f}{suffix}"
        return f"{sign}{sym}{value:,.0f}"

    return big


def md(text: str) -> str:
    """Stop Streamlit reading dollar signs as maths."""
    return text.replace("$", "\\$")


def pct(value: float, places: int = 1) -> str:
    return f"{value * 100:.{places}f}%".replace("-", "−")


# --------------------------------------------------------------------------
# Navigation
# --------------------------------------------------------------------------
def open_company(ticker: str) -> None:
    st.query_params["t"] = ticker


def go_home() -> None:
    st.query_params.clear()
    for key in ("query", "matches", "search_message"):
        st.session_state.pop(key, None)


def run_search() -> None:
    query = st.session_state.get("query", "").strip()
    st.session_state.pop("search_message", None)
    if not query:
        return
    if query.upper() in ("DEMO", "MADE-UP DEMO"):
        st.session_state["matches"] = []
        open_company(data.DEMO_TICKER)
        return
    try:
        matches = data.search(query)
    except data.DataError as error:
        # Search can be limited while quotes still work, so try the text as a ticker.
        if re.fullmatch(r"[A-Za-z0-9.\-]{1,12}", query):
            st.session_state["matches"] = []
            open_company(query.upper())
        else:
            st.session_state["search_message"] = str(error)
        return
    st.session_state["matches"] = matches
    if matches:
        open_company(matches[0]["ticker"])
    else:
        st.session_state["search_message"] = (f"No listed company matches “{query}”. "
                                              "Try the ticker, for example TSCO.L or AAPL.")


def pick_listing() -> None:
    choice = st.session_state.get("listing")
    if choice:
        open_company(choice)
        st.session_state["listing"] = None


def pick_example() -> None:
    choice = st.session_state.get("example")
    if choice:
        st.session_state["matches"] = []
        open_company(EXAMPLES[choice])
        st.session_state["example"] = None


# --------------------------------------------------------------------------
# Figures: downloaded values, overridden by anything the user types
# --------------------------------------------------------------------------
FIGURES = {   # attribute: (label, shown in millions)
    "revenue": ("Revenue, last 12 months", True),
    "ebitda": ("EBITDA, last 12 months", True),
    "net_income": ("Net profit, last 12 months", True),
    "debt": ("Total debt", True),
    "cash": ("Cash and short-term investments", True),
    "other_claims": ("Minority interests and preferred shares", True),
    "shares": ("Shares in issue", True),
    "price": ("Share price", False),
}
MARGIN_KEY = "typed_margin"


def figure_key(ticker: str, name: str) -> str:
    return f"{ticker}|fig|{name}"


def with_overrides(company: data.Company) -> data.Company:
    changes = {}
    for name, (_, millions) in FIGURES.items():
        key = figure_key(company.ticker, name)
        typed = st.session_state.get(key)
        if typed is not None and typed != st.session_state.get(f"{key}|seed"):
            changes[name] = typed * 1e6 if millions else typed
    out = replace(company, **changes)
    if out.price and out.shares:
        out.market_cap = out.price * out.shares
    return out


def figure_box(company: data.Company, name: str) -> None:
    label, millions = FIGURES[name]
    value = getattr(company, name)
    unit = f"{company.currency} millions" if millions and name != "shares" else \
        "millions" if name == "shares" else company.currency
    key = figure_key(company.ticker, name)
    current = None if value is None else round(value / (1e6 if millions else 1), 2 if millions else 4)
    # Refresh an untouched box when new data arrives; never overwrite something the user typed.
    if key not in st.session_state or st.session_state[key] == st.session_state.get(f"{key}|seed"):
        st.session_state[key] = current
    st.session_state[f"{key}|seed"] = current
    st.number_input(f"{label} ({unit})", key=key, format="%.2f", placeholder="Not available, type it in")


# --------------------------------------------------------------------------
# Default assumptions
# --------------------------------------------------------------------------
def yearly_cash_flows(company: data.Company, subtract_pay: bool) -> tuple[list[str], list[float], list[float]]:
    labels, flows, revenues = [], [], []
    for y in company.years:
        if y.revenue is None or y.operating_cash_flow is None or y.capex is None:
            continue
        labels.append(y.label)
        revenues.append(y.revenue)
        flows.append(engine.unlevered_fcf(y.operating_cash_flow, y.capex, y.interest, y.tax_rate,
                                          y.share_based_pay, subtract_pay, y.interest_in_operating))
    return labels, flows, revenues


def past_growth(company: data.Company) -> tuple[float | None, int]:
    revenues = [y.revenue for y in company.years if y.revenue][-4:]
    periods = len(revenues) - 1
    return (engine.cagr(revenues[0], revenues[-1], periods), periods) if periods > 0 else (None, 0)


def setting(ticker: str, name: str, default):
    value = st.session_state.get(f"{ticker}|{name}")
    return default if value is None else value


def discount_rate(company: data.Company) -> tuple[engine.Wacc, str, bool]:
    default_rate, source = data.risk_free(company.report_currency)
    rate = setting(company.ticker, "rf", round(default_rate * 100, 2)) / 100
    erp = setting(company.ticker, "erp", round(data.ERP * 100, 2)) / 100
    beta = setting(company.ticker, "beta", company.beta)
    tax = company.years[-1].tax_rate if company.years else 0.25
    cost_of_debt, estimated = engine.estimate_cost_of_debt(company.interest, company.debt, rate)
    wacc = engine.cost_of_capital(rate, erp, beta, company.market_cap or 0.0, company.debt or 0.0,
                                  cost_of_debt, tax)
    return wacc, source, estimated


def default_assumptions(company: data.Company, subtract_pay: bool) -> dict:
    """Slider starting points, in percent."""
    untouched = {"rf": round(data.risk_free(company.report_currency)[0] * 100, 2) if company.is_demo else None,
                 "erp": round(data.ERP * 100, 2), "beta": 1.0}
    if company.is_demo and all(setting("DEMO", k, v) == v for k, v in untouched.items()):
        margin = 9.5 if subtract_pay else 10.0
        return {"growth": 5.0, "margin": margin, "wacc": 9.0, "terminal": 2.0}
    _, flows, revenues = yearly_cash_flows(company, subtract_pay)
    average = engine.average_margin(flows, revenues)
    growth, _ = past_growth(company)
    wacc, _, _ = discount_rate(company)
    terminal = 1.0 if company.report_currency in ("JPY", "CHF") else 2.0
    return {
        "growth": round(engine.clamp((growth if growth is not None else 0.03) * 100, 0.0, 15.0) * 2) / 2,
        "margin": round(max(average or 0.0, 0.0) * 100, 1),
        "wacc": round(wacc.wacc * 100, 1),
        "terminal": terminal,
    }


SLIDERS = ("growth", "margin", "wacc", "terminal")


def slider_key(ticker: str, name: str) -> str:
    return f"{ticker}|s|{name}"


def reset_sliders(ticker: str, names=SLIDERS) -> None:
    for name in names:
        st.session_state.pop(slider_key(ticker, name), None)


def assumption_slider(ticker: str, name: str, label: str, low: float, high: float, step: float,
                      default: float, help_text: str) -> float:
    key = slider_key(ticker, name)
    low, high = min(low, float(int(default) - 1)), max(high, float(int(default) + 2))
    if name in ("margin", "terminal"):
        low = max(low, 0.0)
    st.session_state.setdefault(key, float(default))
    return st.slider(label, low, high, step=step, key=key, format="%.1f%%", help=help_text)


# --------------------------------------------------------------------------
# Peers
# --------------------------------------------------------------------------
def load_peers(company: data.Company) -> tuple[list[data.Peer], list[str]]:
    """Returns the peers to use and any problems worth telling the user."""
    if company.is_demo:
        return data.demo_peers(), []
    key = f"{company.ticker}|peers"
    problems: list[str] = []
    if key not in st.session_state:
        try:
            with st.spinner("Finding comparable companies…"):
                st.session_state[key] = data.suggest_peers(company.ticker, company.name, company.industry,
                                                           company.industry_key, company.market_cap)
        except data.DataError as error:
            st.session_state[key] = []
            st.session_state[f"{key}|error"] = f"Couldn't suggest comparable companies. {error} Add tickers yourself."
    if not st.session_state[key] and st.session_state.get(f"{key}|error"):
        problems.append(st.session_state[f"{key}|error"])
    peers = []
    tickers = [t.strip().upper() for t in st.session_state[key] if t.strip().upper() != company.ticker.upper()]
    if tickers:
        with st.spinner("Loading comparable companies…"):
            for ticker in tickers:
                try:
                    peers.append(data.load_peer(ticker, company.currency))
                except data.RateLimited as error:
                    problems.append(str(error))
                    break
                except data.DataError:
                    problems.append(f"Couldn't load {ticker}, so it is left out.")
                except Exception:
                    problems.append(f"{ticker} has unusable data, so it is left out.")
    return peers, problems


def peer_analysis(company: data.Company, peers: list[data.Peer]) -> dict:
    ev_ebitda = [engine.multiple(p.enterprise_value, p.ebitda) for p in peers]
    pe = [engine.multiple(p.market_cap, p.net_income) for p in peers]
    stats_ev = None if data.is_lender(company) else engine.peer_stats(ev_ebitda, engine.EV_EBITDA_CAP)
    stats_pe = engine.peer_stats(pe, engine.PE_CAP)
    net_debt = None if company.debt is None or company.cash is None else company.debt - company.cash
    implied_ev = implied_pe = None
    if stats_ev and net_debt is not None and company.ebitda and company.ebitda > 0 and company.shares:
        implied_ev = [engine.price_from_ev_ebitda(m, company.ebitda, net_debt, company.other_claims,
                                                  company.shares)
                      for m in (stats_ev.p25, stats_ev.median, stats_ev.p75)]
    if stats_pe and company.net_income and company.net_income > 0 and company.shares:
        implied_pe = [engine.price_from_pe(m, company.net_income, company.shares)
                      for m in (stats_pe.p25, stats_pe.median, stats_pe.p75)]
    own_ev = None
    if company.market_cap and net_debt is not None:
        own_ev = engine.multiple(company.market_cap + net_debt + company.other_claims, company.ebitda)
    return {"ev_ebitda": ev_ebitda, "pe": pe, "stats_ev": stats_ev, "stats_pe": stats_pe,
            "implied_ev": implied_ev, "implied_pe": implied_pe, "own_ev": own_ev,
            "own_pe": engine.multiple(company.market_cap, company.net_income)}


# --------------------------------------------------------------------------
# Page sections
# --------------------------------------------------------------------------
def headline(company, inputs, result, implied, money) -> None:
    price = company.price
    history, periods = past_growth(company)
    value = result.value_per_share
    gap = value / price - 1
    view = "cheap" if gap > 0.10 else "expensive" if gap < -0.10 else "close to fairly priced"
    shown_price = html.escape(money(price))
    if implied is None:
        side = "below" if value > price else "above"
        sentence = (f"No growth rate between −50% and 80% a year makes the cash flows worth "
                    f"<b>{shown_price}</b>. The price sits far {side} what these assumptions support.")
    else:
        direction = "grows" if implied >= 0 else "shrinks"
        sentence = (f"At <b>{shown_price}</b>, the market is betting that cash flow {direction} about "
                    f"<b>{pct(abs(implied))} a year</b> for five years. "
                    f"If you think {pct(inputs.growth)}, the shares look <b>{view}</b>.")
    difference = f"{abs(gap):.0%} {'above' if gap >= 0 else 'below'} today's price"
    if value <= 0:
        difference = "Debt is larger than the value of the cash flows"
    ui.headline(company.ticker, sentence, [
        ("Cash flow value per share", money(max(value, 0)), difference),
        ("Growth the price implies", "n/a" if implied is None else pct(implied), "a year for 5 years, then fading"),
        (f"Revenue growth, last {periods} years" if periods else "Past revenue growth",
         "n/a" if history is None else pct(history), "a year" if history is not None else "not enough history"),
    ])


def prove_wrong(company, inputs, result, implied, wacc, money) -> None:
    price = company.price
    value = result.value_per_share
    cheap = value >= price
    fair = abs(value / price - 1) <= 0.10
    if fair:
        lead = ("On your assumptions the shares are close to fairly priced. These are the levels at which the value "
                "equals today's price exactly, changing one assumption at a time.")
    else:
        lead = (f"You would be wrong to call the shares {'cheap' if cheap else 'expensive'} if any one of these "
                "turns out to be true, with everything else as you set it.")
    history, periods = past_growth(company)
    _, flows, revenues = yearly_cash_flows(company, st.session_state.get(f"{company.ticker}|sbc", False))
    margins = [f / r for f, r in zip(flows, revenues) if r][-4:]
    below, above = ("below", "above") if cheap else ("above", "below")

    margin_range = "No history"
    if margins:
        low, high = pct(min(margins)), pct(max(margins))
        margin_range = (low if low == high else f"{low} to {high}") + f" over {len(margins)} years"

    def limit(number, side):
        return "Nothing closes the gap" if number is None else f"{side.capitalize()} {pct(number)}"

    rows = [
        ("Growth, years 1 to 5", pct(inputs.growth), limit(implied, below),
         f"{pct(history)} a year over {periods} years" if history is not None else "No history"),
        ("Cash margin", pct(inputs.margin), limit(engine.breakeven_margin(price, inputs), below), margin_range),
        ("Discount rate", pct(inputs.wacc), limit(engine.breakeven_wacc(price, inputs), above),
         f"{pct(wacc.wacc)} from market data"),
        ("Long-run growth", pct(inputs.terminal_growth),
         limit(engine.breakeven_terminal_growth(price, inputs), below), "Rarely above inflation plus a little"),
    ]
    ui.proof(company.ticker, lead, "Value equals price" if fair else "You're wrong if it is", rows)
    with st.container(key="curvepanel"):
        ui.panel_title("Value per share at each growth rate")
        st.plotly_chart(charts.reverse_curve(inputs, price, implied, money, symbol(company.currency)),
                        config=charts.CONFIG, theme=None, key="curve")


def what_matters(company, inputs, result, money) -> None:
    names = {"growth": "Growth, years 1 to 5", "margin": "Cash margin", "wacc": "Discount rate",
             "terminal_growth": "Long-run growth"}
    ranked = engine.sensitivities(inputs)
    top = ranked[0]
    low, high = sorted((top.value_at_low, top.value_at_high))
    parts = []
    share_text = ""
    if result.enterprise_value > 0:
        share_text = f"{result.share_after_first_years:.0%} of the value comes from after year five."
        total = result.enterprise_value
        slices = [("Years 1 to 5", result.pv_first_years / total, charts.MARKET_GREY)]
        if inputs.fade_years:
            slices.append((f"Years 6 to {5 + inputs.fade_years}", result.pv_fade_years / total, "#8fbdee"))
        slices.append((f"After year {5 + inputs.fade_years}", result.pv_terminal / total, charts.DCF_BLUE))
        parts = [{"label": f"{label}: {share:.0%}", "share": share, "colour": colour}
                 for label, share, colour in slices]
    ui.drivers(company.ticker, {
        "lead_strong": f"{names[top.key]} matters most.",
        "lead": (f"Moving it by {top.shock * 100:.1f} points either way takes the value from {money(low)} "
                 f"to {money(high)} a share."),
        "base": result.value_per_share,
        "items": [{"key": s.key, "label": f"{names[s.key]} ±{s.shock * 100:.1f} points",
                   "low": s.value_at_low, "high": s.value_at_high,
                   "low_text": money(s.value_at_low), "high_text": money(s.value_at_high),
                   "low_note": f"{names[s.key]} {pct(s.low_input)}",
                   "high_note": f"{names[s.key]} {pct(s.high_input)}"} for s in ranked],
        "share_text": share_text, "parts": parts})


def add_peers_control(company: data.Company) -> None:
    key = f"{company.ticker}|peers"
    current = st.session_state.get(key, [])
    widget = f"{company.ticker}|peerbox"
    st.session_state.setdefault(widget, current)

    def save():
        cleaned = [t.strip().upper() for t in st.session_state[widget] if t.strip()]
        st.session_state[key] = list(dict.fromkeys(cleaned))

    st.multiselect("Comparable companies (remove any, or type a ticker and press Enter)",
                   options=list(dict.fromkeys(current + st.session_state[widget])), key=widget,
                   accept_new_options=True, on_change=save, placeholder="Add a ticker, e.g. SBRY.L")


def peers_tab(company, peers, problems, analysis, money, big) -> None:
    if not company.is_demo:
        add_peers_control(company)
    for problem in problems:
        st.warning(md(problem))
    if data.is_lender(company):
        st.caption("EV/EBITDA is left out: for lenders and insurers, borrowing is the business.")
    if peers:
        keep_ev = engine.drop_outliers(analysis["ev_ebitda"], engine.EV_EBITDA_CAP)
        keep_pe = engine.drop_outliers(analysis["pe"], engine.PE_CAP)

        def shown(value, keep):
            if value is None:
                return "n/a (loss or missing)"
            return f"{value:.1f}x" if keep else f"{value:.1f}x, outlier"

        rows = [{"Company": p.name, "Ticker": "made up" if company.is_demo else p.ticker,
                 "Market value": big(p.market_cap), "EV/EBITDA": shown(v, kv), "P/E": shown(e, ke)}
                for p, v, e, kv, ke in zip(peers, analysis["ev_ebitda"], analysis["pe"], keep_ev, keep_pe)]
        if data.is_lender(company):
            for row in rows:
                row.pop("EV/EBITDA")
        st.dataframe(pd.DataFrame(rows), hide_index=True)

    summary = []
    for label, stats, own, implied in (
            ("EV/EBITDA", analysis["stats_ev"], analysis["own_ev"], analysis["implied_ev"]),
            ("P/E", analysis["stats_pe"], analysis["own_pe"], analysis["implied_pe"])):
        if label == "EV/EBITDA" and data.is_lender(company):
            continue
        if not stats:
            st.info(f"{label}: fewer than 3 usable peers, so no range. Add more companies above.")
            continue
        summary.append({
            "Ratio": label, f"{company.name}": "n/a" if own is None else f"{own:.1f}x",
            "Peers, lower quarter": f"{stats.p25:.1f}x", "Peer median": f"{stats.median:.1f}x",
            "Peers, upper quarter": f"{stats.p75:.1f}x",
            "Price at median": money(implied[1]) if implied else "n/a (company figure missing or negative)"})
    if summary:
        st.table(pd.DataFrame(summary).set_index("Ratio"))
    st.caption("Both ratios are calculated here from market value, debt, cash and the last 12 months of profit. "
               "Losses and outliers are dropped.")


def forecast_tab(company, inputs, result, subtract_pay, money, big) -> None:
    labels, flows, _ = yearly_cash_flows(company, subtract_pay)
    st.plotly_chart(charts.cash_flows(labels[-4:], flows[-4:], result.cash_flows, big, symbol(company.currency)), config=charts.CONFIG,
                    theme=None, key="flows")
    table = pd.DataFrame({
        "Year": [str(n) for n in range(1, len(result.cash_flows) + 1)],
        "Growth": [pct(g) for g in result.growth_path],
        "Free cash flow": [big(f) for f in result.cash_flows],
        "Worth today": [big(v) for v in result.present_values]})
    st.dataframe(table, hide_index=True)
    bridge = [("Present value of years 1 to " + str(len(result.cash_flows)), big(sum(result.present_values))),
              (f"Present value of everything after (grows {pct(inputs.terminal_growth)} a year)",
               big(result.pv_terminal)),
              ("Enterprise value", big(result.enterprise_value)),
              ("Less debt, net of cash", big(inputs.net_debt)),
              ("Less minority interests and preferred shares", big(inputs.other_claims)),
              ("Value to shareholders", big(result.equity_value)),
              ("Shares", f"{inputs.shares / 1e6:,.1f}m"),
              ("Value per share", money(result.value_per_share))]
    st.table(pd.DataFrame(bridge, columns=["Step", "Amount"]).set_index("Step"))


def inputs_tab(company, downloaded, wacc, source, debt_estimated, dcf_on) -> None:
    st.markdown("**Company figures.** Downloaded automatically. Type over any of them.")
    columns = st.columns(2)
    for index, name in enumerate(FIGURES):
        with columns[index % 2]:
            figure_box(downloaded, name)
    if dcf_on:
        st.markdown("**Discount rate inputs**")
        ticker = company.ticker
        columns = st.columns(3)
        for column, name, label, value in (
                (columns[0], "rf", "Government bond yield (%)", round(wacc.risk_free * 100, 2)),
                (columns[1], "erp", "Equity risk premium (%)", round(wacc.erp * 100, 2)),
                (columns[2], "beta", "Beta", round(wacc.beta_raw if wacc.beta_raw is not None else 1.0, 2))):
            st.session_state.setdefault(f"{ticker}|{name}", float(value))
            column.number_input(label, key=f"{ticker}|{name}", step=0.05, format="%.2f",
                                on_change=reset_sliders, args=(ticker, ("wacc",)))
        beta_note = "Yahoo gave none, so 1.0 is assumed" if company.beta is None else f"{company.beta_source}: {company.beta:.2f}"
        build = [("Beta used (kept between 0.6 and 2.0)", f"{wacc.beta:.2f} ({beta_note})"),
                 ("Cost of equity = bond yield + beta × risk premium", pct(wacc.cost_of_equity, 2)),
                 ("Cost of debt before tax" + (" (estimate: yield + 1.5 points)" if debt_estimated else ""),
                  pct(wacc.cost_of_debt, 2)),
                 ("Tax rate", pct(wacc.tax_rate)),
                 ("Weight of equity / debt", f"{wacc.equity_weight:.0%} / {wacc.debt_weight:.0%}"),
                 ("Weighted average cost of capital", pct(wacc.wacc, 2))]
        st.table(pd.DataFrame(build, columns=["Step", "Value"]).set_index("Step"))
        st.caption(f"Bond yield: {source}. Risk premium default: {data.ERP_SOURCE}.")
    for note in company.notes:
        st.caption(md(note))
    st.caption("Source: invented figures." if company.is_demo else
               "Source: Yahoo Finance, through the yfinance library. It can be late or wrong, so check big calls "
               "against the annual report.")


def missing_figures(company: data.Company, dcf_on: bool) -> list[str]:
    needed = ["price", "shares"] + (["revenue", "debt", "cash"] if dcf_on else [])
    return [name for name in needed if getattr(company, name) is None]


# --------------------------------------------------------------------------
# Everything that reacts to a control. Only this part reruns when one moves.
# --------------------------------------------------------------------------
@st.fragment
def workbench(raw: data.Company) -> None:
    ticker = raw.ticker
    company = with_overrides(raw)
    money, big = money_formatter(company.currency), big_formatter(company.currency)
    blocked = data.dcf_block_reason(company)
    dcf_on = blocked is None

    gaps = missing_figures(company, dcf_on)
    if gaps:
        st.warning("Yahoo Finance didn't provide: " + ", ".join(FIGURES[g][0].lower() for g in gaps) +
                   ". Type the figures below to carry on.")
        # Keep every downloaded gap on screen until all are filled, so earlier entries are not dropped.
        for name in missing_figures(raw, dcf_on):
            figure_box(raw, name)
        return

    subtract_pay = st.session_state.get(f"{ticker}|sbc", False)
    wacc, rf_source, debt_estimated = discount_rate(company)
    inputs = result = implied = None
    history_missing = False
    if dcf_on:
        defaults = default_assumptions(company, subtract_pay)
        _, flows, revenues = yearly_cash_flows(company, subtract_pay)
        history_missing = engine.average_margin(flows, revenues) is None
        fade = st.session_state.get(f"{ticker}|fade", 5)
        values = {name: st.session_state.get(slider_key(ticker, name), defaults[name]) for name in SLIDERS}
        inputs = engine.Inputs(
            revenue=company.revenue, margin=values["margin"] / 100, growth=values["growth"] / 100,
            wacc=values["wacc"] / 100, terminal_growth=min(values["terminal"], values["wacc"] - 1) / 100,
            net_debt=company.debt - company.cash, shares=company.shares, other_claims=company.other_claims,
            fade_years=fade)
        if inputs.margin > 0:
            result = engine.dcf(inputs)
            implied = engine.implied_growth(company.price, inputs)

    # ---- headline, shown before the slower downloads of similar companies ----
    if result is not None:
        headline(company, inputs, result, implied, money)
    elif dcf_on:
        ui.headline(ticker, "Free cash flow has not been positive here, so there is nothing to value yet. "
                    "<b>Set the cash margin you think the business can reach.</b>" if not history_missing else
                    "The cash flow history is missing. <b>Set a cash margin</b> (free cash flow as a share of "
                    "revenue) to run the valuation.", [])
    peers, problems = load_peers(company)
    analysis = peer_analysis(company, peers)
    if not dcf_on:
        stats, own = analysis["stats_pe"], analysis["own_pe"]
        if stats and own:
            relation = "a higher" if own > stats.median * 1.1 else "a lower" if own < stats.median * 0.9 \
                else "about the same"
            join = "than" if relation != "about the same" else "as"
            ui.headline(ticker, f"At <b>{html.escape(money(company.price))}</b>, the shares trade on "
                        f"<b>{own:.1f} times</b> profit, {relation} multiple {join} similar companies at "
                        f"<b>{stats.median:.1f} times</b>.", [])
        st.info(f"**No cash flow valuation for this company.** {blocked} Use the comparison with similar "
                "companies instead.")

    # ---- chart and assumptions ------------------------------------------
    ui.anchor("valuation")
    with st.container(key="valuation"):
        chart_area, controls = st.columns([2.25, 1], gap="medium") if dcf_on else (st.container(), None)

    if dcf_on:
        with controls, st.container(key="controls"):
            if result is not None:
                value = max(result.value_per_share, 0)
                gap = result.value_per_share / company.price - 1
                tone = "up" if gap > 0.10 else "down" if gap < -0.10 else "flat"
                difference = f"{abs(gap):.0%} {'above' if gap >= 0 else 'below'} {money(company.price)}"
                ui.readout(ticker, money(value), difference, tone)
            ui.panel_title("Your assumptions")
            assumption_slider(ticker, "growth", "Growth a year, years 1 to 5", -10.0, 30.0, 0.5,
                              defaults["growth"], "How fast revenue, and so cash flow, grows. Starts at past "
                              "revenue growth, kept between 0% and 15%.")
            assumption_slider(ticker, "margin", "Cash margin", 0.0, 50.0, 0.1, defaults["margin"],
                              "Free cash flow as a share of revenue. Starts at the average of up to 4 years.")
            assumption_slider(ticker, "wacc", "Discount rate", 5.0, 18.0, 0.1, defaults["wacc"],
                              "The yearly return investors need (WACC). Higher means future cash is worth less.")
            assumption_slider(ticker, "terminal", "Long-run growth", 0.0, 4.0, 0.1, defaults["terminal"],
                              "Growth for ever, after the forecast ends.")
            st.button("Reset to defaults", on_click=reset_sliders, args=(ticker,), key="reset", width="stretch")
            with st.expander("More options"):
                st.session_state.setdefault(f"{ticker}|fade", 5)
                st.select_slider("Years of fading growth after year 5", options=list(range(6)),
                                 key=f"{ticker}|fade")
                st.toggle("Treat share-based pay as a cash cost", key=f"{ticker}|sbc",
                          on_change=reset_sliders, args=(ticker, ("margin",)))
                st.toggle("Show analyst price targets", key=f"{ticker}|targets")

    with chart_area, st.container(key="fieldpanel"):
        ui.panel_title("What a share is worth, method by method")
        bars = []
        if result is not None:
            low, high = engine.dcf_range(inputs)
            bars.append(("Cash flow value (DCF)", low, result.value_per_share, high, "dcf",
                         "Discounted cash flow", "Discount rate ±1 point, long-run growth ±0.5 points"))
        for label, implied_prices in (("Peers, EV/EBITDA", analysis["implied_ev"]),
                                      ("Peers, P/E", analysis["implied_pe"])):
            if implied_prices:
                bars.append((label, *implied_prices, "peers", "Similar companies",
                             "Middle half of peers, mark at the median"))
        if company.low_52w and company.high_52w:
            bars.append(("Last 52 weeks", company.low_52w, None, company.high_52w, "market", "Where it has traded",
                         "Lowest to highest price"))
        if st.session_state.get(f"{ticker}|targets") and company.target_low and company.target_high:
            count = f"{company.analysts} analysts, " if company.analysts else ""
            bars.append(("Analyst targets", company.target_low, company.target_mean, company.target_high,
                         "market", "Next 12 months", count + "mark at the average"))
        field = [{"label": label, "low": max(low, 0), "high": max(high, 0),
                  "mid": None if mid is None else max(mid, 0), "kind": kind, "note": note,
                  "hover": f"{money(low)} to {money(high)}. {how}."}
                 for label, low, mid, high, kind, note, how in bars]
        if field:
            ui.football_field(ticker, field, company.price, money)
        else:
            st.info("Not enough data for a valuation range yet. Add comparable companies or missing figures below.")

    # ---- the bet, tested -------------------------------------------------
    if result is not None:
        ui.section("prove", "Prove it wrong", "Where your view stops holding, one assumption at a time.")
        prove_wrong(company, inputs, result, implied, wacc, money)
        ui.section("drivers", "What matters most", "The assumption to argue about first.")
        what_matters(company, inputs, result, money)

    ui.section("numbers", "The numbers", "Every figure can be checked, and most can be changed.")
    with st.container(key="numbers"):
        names = ["Similar companies"] + (["Cash flow forecast"] if result is not None else []) + \
                ["Figures and sources"]
        tabs = dict(zip(names, st.tabs(names)))
        if result is not None:
            with tabs["Cash flow forecast"]:
                forecast_tab(company, inputs, result, subtract_pay, money, big)
        with tabs["Similar companies"]:
            peers_tab(company, peers, problems, analysis, money, big)
        with tabs["Figures and sources"]:
            inputs_tab(company, raw, wacc, rf_source, debt_estimated, dcf_on)


# --------------------------------------------------------------------------
# Page
# --------------------------------------------------------------------------
def search_box() -> None:
    st.text_input("Search for a listed company", key="query", on_change=run_search,
                  placeholder="Company name or ticker, then Enter", label_visibility="collapsed")
    if st.session_state.get("search_message"):
        st.warning(md(st.session_state["search_message"]))


def top_bar():
    """Returns the slot for the section links, filled once the company is known."""
    left, middle, right = st.columns([1, 2, 2.3], vertical_alignment="center")
    with left:
        ui.brand()
    with middle:
        search_box()
    return right.empty()


def landing() -> None:
    ui.brand()
    with st.container(key="hero"):
        ui.lens()
        left, right = st.columns([1.35, 1], gap="large", vertical_alignment="bottom")
        with left:
            ui.hero_headline("What is the share price betting on?")
        with right:
            ui.lede("Type a listed company. DealLens values it two ways and works out the growth the market "
                    "is paying for.")
            search_box()
            st.pills("Or start with one of these", list(EXAMPLES), key="example", on_change=pick_example)
    ui.cards()


def keep_exchange_rate(ticker: str) -> None:
    st.session_state[f"{ticker}|fxrate"] = st.session_state.get(f"{ticker}|fx")


def company_page(ticker: str, links) -> None:
    if not re.fullmatch(r"[A-Z0-9.\-=^&]{1,20}", ticker):
        st.warning("That isn't a ticker. Search by company name above.")
        return
    manual_rate = st.session_state.get(f"{ticker}|fxrate")
    try:
        if ticker == data.DEMO_TICKER:
            company = data.demo_company()
        else:
            with st.spinner(f"Loading {ticker}…"):
                company = data.load_company(ticker, manual_rate)
    except data.DataError as error:
        st.error(md(str(error)))
        if "exchange rate" in str(error):
            st.number_input("Type the exchange rate: value of 1 unit of the accounts currency in the share's "
                            "currency", min_value=0.0, value=None, format="%.5f", key=f"{ticker}|fx",
                            on_change=keep_exchange_rate, args=(ticker,))
        first, second, _ = st.columns([1, 2, 3])
        first.button("Try again")
        second.button("Open the made-up demo company", on_click=open_company, args=(data.DEMO_TICKER,))
        return
    except Exception:
        st.error(f"Something in the data for {ticker} couldn't be read. Try another listing.")
        st.button("Open the made-up demo company", on_click=open_company, args=(data.DEMO_TICKER,))
        return

    money = money_formatter(company.currency)
    meta = ", ".join(part for part in (
        "" if company.is_demo else f"{company.ticker} on {company.exchange}".strip(),
        company.exchange if company.is_demo else company.industry) if part)
    price = "n/a" if company.price is None else money(company.price)
    valued = data.dcf_block_reason(company) is None
    with links:
        ui.nav_links([("valuation", "Valuation")] +
                     ([("prove", "Prove it wrong"), ("drivers", "What matters most")] if valued else []) +
                     [("numbers", "The numbers")])
    ui.company_header(company.name, meta, price, company.is_demo)

    others = {m["ticker"]: f"{m['name']} ({m['ticker']}, {m['exchange']})"
              for m in st.session_state.get("matches", []) if m["ticker"] != ticker}
    if others:
        with st.popover("Not the one you meant?"):
            st.pills("Other matches", list(others)[:6], key="listing", on_change=pick_listing,
                     format_func=lambda t: others.get(t, t), label_visibility="collapsed")

    workbench(company)


selected = st.query_params.get("t")
if selected:
    company_page(selected.upper(), top_bar())
else:
    landing()
ui.footer()
