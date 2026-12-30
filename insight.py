"""Your own view: evidence drawn from the figures, today's stories, and a pitch you can copy."""
from __future__ import annotations

import datetime
import html
import time
from types import SimpleNamespace
from urllib.parse import quote_plus

import streamlit as st

import data
import engine
import ui
from assumptions import past_growth, yearly_cash_flows
from formats import md, pct

STANCES = ("Buy", "Wait", "Avoid")
NOTE_LIMIT = 400


# --------------------------------------------------------------------------
# Evidence: what the figures say, sorted into for and against. No verdict: that is the user's job.
# --------------------------------------------------------------------------
def evidence(v: SimpleNamespace) -> tuple[dict[str, str], dict[str, str]]:
    """{short name: sentence} for and against. The short names stay put while the wording follows the sliders."""
    c, money = v.company, v.money
    good, bad = {}, {}

    def add(name: str, is_good: bool, text: str) -> None:
        (good if is_good else bad)[name] = text

    if v.result is not None:
        gap = v.result.value_per_share / c.price - 1
        if abs(gap) > 0.10:
            add("value", gap > 0, f"Cash flow value of {money(max(v.result.value_per_share, 0))} is {abs(gap):.0%} "
                         f"{'above' if gap > 0 else 'below'} the price")
        past, years = past_growth(c)
        if v.implied is not None and past is not None and abs(past - v.implied) > 0.01:
            add("growth", past > v.implied, f"The price needs {pct(v.implied)} growth a year; revenue has grown {pct(past)} "
                                  f"over {years} years")
        if v.result.terminal_share > 0.6:
            add("distant", False, f"{v.result.terminal_share:.0%} of the value comes from the distant future, the hardest part to know")
        labels, flows, revenues = yearly_cash_flows(c, False)
        if len(flows) >= 3:
            change = flows[-1] / revenues[-1] - flows[0] / revenues[0]
            if abs(change) > 0.01:
                add("margin", change > 0, f"Cash margin went from {pct(flows[0] / revenues[0])} in {labels[0]} to "
                                f"{pct(flows[-1] / revenues[-1])} in {labels[-1]}")
    if v.bank is not None:
        add("roe", v.bank.actual_roe > v.bank.implied_roe,
            f"The price assumes a {pct(v.bank.implied_roe)} return on equity; it made {pct(v.bank.actual_roe)}")
    for name, own, stats in (("EV/EBITDA", v.analysis["own_ev"], v.analysis["stats_ev"]),
                             ("P/E", v.analysis["own_pe"], v.analysis["stats_pe"])):
        if own and stats and abs(own / stats.median - 1) > 0.10:
            add(name, own < stats.median, f"{name} of {own:.1f}x against {stats.median:.1f}x for similar companies")
    if not data.is_lender(c) and c.ebitda and c.ebitda > 0 and None not in (c.debt, c.cash):
        leverage = (c.debt - c.cash) / c.ebitda
        if leverage < 1:
            add("debt", True, "More cash than debt" if leverage < 0 else f"Low debt: {leverage:.1f}x EBITDA after cash")
        elif leverage > 3:
            add("debt", False, f"High debt: {leverage:.1f}x EBITDA after cash")
    if v.deal is not None:
        floor = engine.lbo_price_for_return(v.deal, 0.20)
        if floor and floor > c.price:
            add("buyout", True, f"A buyout firm could pay {money(floor)} and still earn 20% a year")
    if c.low_52w and c.high_52w and c.high_52w > c.low_52w:
        place = (c.price - c.low_52w) / (c.high_52w - c.low_52w)
        if place < 0.2 or place > 0.8:
            add("range", place < 0.2, f"Trading near its 52-week {'low' if place < 0.2 else 'high'}")
    return good, bad


def challenge(v: SimpleNamespace, stance: str) -> str | None:
    """Point out when the chosen side and the user's own sliders disagree."""
    value = v.result.value_per_share if v.result is not None else v.bank.value if v.bank is not None else None
    if value is None:
        return None
    gap = value / v.company.price - 1
    where = f"{abs(gap):.0%} {'above' if gap > 0 else 'below'} today's price"
    if stance == "Buy" and gap < 0.10:
        return f"Your own sliders put the value {where}. What do you know that they don't show?"
    if stance == "Avoid" and gap > -0.10:
        return f"Your own sliders put the value {where}. Which slider is too generous?"
    if stance == "Wait" and abs(gap) > 0.25:
        return f"Your own sliders put the value {where}. What are you waiting for?"
    return None


def change_my_mind(v: SimpleNamespace) -> str | None:
    if v.bank is not None:
        return f"return on equity settles at {pct(v.bank.implied_roe)}, which is what the price assumes"
    if v.result is None or v.implied is None:
        return None
    side = "below" if v.result.value_per_share >= v.company.price else "above"
    margin = engine.breakeven_margin(v.company.price, v.inputs)
    text = f"growth over five years comes in {side} {pct(v.implied)} a year"
    return text + (f", or the cash margin goes {side} {pct(margin)}" if margin is not None else "")


# --------------------------------------------------------------------------
# Stories
# --------------------------------------------------------------------------
def age(published: int) -> str:
    hours = max(int((time.time() - published) / 3600), 0)
    if hours < 1:
        return "just now"
    return f"{hours}h ago" if hours < 48 else f"{hours // 24} days ago"


def load_stories(v: SimpleNamespace) -> dict:
    """Kept for the visit, so moving a slider never waits for the news."""
    key = f"{v.company.ticker}|stories"
    if key not in st.session_state:
        rivals = tuple(p.name for p in v.peers[:4])
        with st.spinner("Loading today's stories…"):
            company, industry, failed = data.stories(v.company.name, v.company.industry_key, rivals)
        st.session_state[key] = {"company": company, "industry": industry, "failed": failed,
                                 "at": datetime.datetime.now(datetime.timezone.utc)}
    return st.session_state[key]


def stories_list(title: str, items: list) -> None:
    rows = "".join(
        f'<li><a href="{html.escape(s.link, quote=True)}" target="_blank" rel="noopener noreferrer">'
        f'{html.escape(s.title)}</a><span>{html.escape(s.publisher)}, {age(s.published)}</span></li>' for s in items)
    ui.panel_title(title)
    st.html(f'<ul class="stories">{rows}</ul>' if rows else '<p class="nostories">Nothing in the last three weeks.</p>')


def stories_section(v: SimpleNamespace) -> list:
    c = v.company
    ui.section("news", "In the news", "What could move these numbers next.")
    with st.container(key="newspanel"):
        if c.is_demo:
            st.info("The made-up company has no news. Open a real one to see today's stories.")
            return []
        found = load_stories(v)
        left, right = st.columns(2, gap="large")
        with left:
            stories_list(c.name, found["company"])
        with right:
            stories_list(c.industry or "Industry", found["industry"])
        if found["failed"]:
            st.warning("Some stories couldn't be loaded.")
        topic = quote_plus(f"{c.industry.replace('—', ' ')} industry")
        name = quote_plus(c.name)
        st.html('<p class="more">Search for more: '
                f'<a href="https://www.ft.com/search?q={name}&amp;sort=date" target="_blank" rel="noopener">FT</a> '
                f'<a href="https://news.google.com/search?q={name}" target="_blank" rel="noopener">Google News, company</a> '
                f'<a href="https://news.google.com/search?q={topic}" target="_blank" rel="noopener">Google News, industry</a></p>')
        left, right = st.columns([4, 1], vertical_alignment="center")
        left.caption(f"Loaded at {found['at']:%H:%M} UTC from Yahoo Finance. Larger news organisations come first.")
        if right.button("Refresh", key="refresh_news", width="stretch"):
            data.stories.clear()
            data._news.clear()
            st.session_state.pop(f"{c.ticker}|stories", None)
            st.rerun(scope="fragment")
        return found["company"] + found["industry"]


# --------------------------------------------------------------------------
# The view itself
# --------------------------------------------------------------------------
def pitch(v: SimpleNamespace, stance: str, reasons: list[str], risks: list[str], note: str, stories: list) -> str:
    c, money = v.company, v.money
    out = [f"{c.name} ({c.ticker}) at {money(c.price)}: {stance.upper()}"]
    if v.result is not None:
        bet = "" if v.implied is None else (f"The price assumes cash flow {'grows' if v.implied >= 0 else 'shrinks'} "
                                            f"{pct(abs(v.implied))} a year for five years. ")
        out.append(f"{bet}I assume {pct(v.inputs.growth)}, which makes a share worth "
                   f"{money(max(v.result.value_per_share, 0))}.")
    elif v.bank is not None:
        out.append(f"The price assumes a {pct(v.bank.implied_roe)} return on equity. I assume {pct(v.bank.roe)}, which "
                   f"makes a share worth {money(v.bank.value)}.")
    if note.strip():
        out.append("Why I see it differently: " + note.strip())
    for title, lines in (("What supports it:", reasons), ("What worries me:", risks),
                         ("In the news:", [f"{s.title} ({s.publisher}, {s.day})" for s in stories])):
        if lines:
            out.append(title + "\n" + "\n".join(f"- {line}" for line in lines))
    limit = change_my_mind(v)
    if limit:
        out.append(f"I'd change my mind if {limit}.")
    return "\n\n".join(out)


def saved_view(ticker: str) -> tuple[str | None, str]:
    state = st.session_state
    return (state.get(f"{ticker}|stance") or state.get(f"{ticker}|stance|kept"),
            state.get(f"{ticker}|note", state.get(f"{ticker}|note|kept", "")))


def view_section(v: SimpleNamespace, stories: list) -> None:
    c, ticker = v.company, v.company.ticker
    good, bad = evidence(v)
    ui.section("view", "Your view", "The numbers don't decide. You do.")
    with st.container(key="viewpanel"):
        for name in ("stance", "note"):      # bring back what was typed before visiting another page
            if f"{ticker}|{name}" not in st.session_state and f"{ticker}|{name}|kept" in st.session_state:
                st.session_state[f"{ticker}|{name}"] = st.session_state[f"{ticker}|{name}|kept"]
        stance = st.segmented_control("Your side", STANCES, key=f"{ticker}|stance")
        left, right = st.columns(2, gap="large")
        with left:
            ui.panel_title("What the figures say for it")
            reasons = [t for name, t in good.items() if st.checkbox(md(t), key=f"{ticker}|for|{name}")]
            if not good:
                st.caption("Nothing in the figures supports buying on these assumptions.")
        with right:
            ui.panel_title("What the figures say against it")
            risks = [t for name, t in bad.items() if st.checkbox(md(t), key=f"{ticker}|against|{name}")]
            if not bad:
                st.caption("Nothing in the figures warns against it. Look harder: that is rare.")
        note = st.text_area("Why do you see it differently from the market?", key=f"{ticker}|note", max_chars=NOTE_LIMIT,
                            placeholder="One reason the price is wrong, and the evidence for it.")
        by_title = {s.title: s for s in stories}
        chosen = st.multiselect("Stories behind your view (up to 3)", list(by_title), key=f"{ticker}|picked",
                                max_selections=3, placeholder="Pick from the headlines above") if by_title else []
        st.session_state[f"{ticker}|stance|kept"], st.session_state[f"{ticker}|note|kept"] = stance, note
        if not stance:
            st.info("Pick a side and tick the evidence you believe. Your pitch writes itself here.")
            return
        question = challenge(v, stance)
        if question:
            st.warning(md(question))
        ui.panel_title("Your pitch")
        st.code(pitch(v, stance, reasons, risks, note, [by_title[t] for t in chosen]), language=None, wrap_lines=True)
        st.caption("Copy it with the button in the corner. Your side and reason also go into the PDF and into the "
                   "link you copy. This is your opinion for education, not investment advice.")
