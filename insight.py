"""Today's stories, and your own view in plain words."""
from __future__ import annotations

import datetime
import html
import time
from dataclasses import dataclass, replace
from types import SimpleNamespace
from urllib.parse import quote_plus

import streamlit as st

import data
import engine
import ui
from assumptions import past_growth, slider_key
from formats import pct

NOTE_LIMIT = 400
SHOW_VIEW = False     # "Your view" is off the page for now; its code is kept for a comments section later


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
# Your view: pick a future, say why, read it back
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Future:
    name: str
    what: str          # follows "cash flow" or "the bank"
    rate: float        # yearly growth, or return on equity for a bank
    value: float       # worth of a share if it happens


def moves(rate: float) -> str:
    return "stays flat" if abs(rate) < 0.0005 else f"{'grows' if rate > 0 else 'shrinks'} {pct(abs(rate))} a year"


def verdict(value: float, price: float) -> str:
    return "cheap" if value > price * 1.10 else "expensive" if value < price * 0.90 else "fairly priced"


def futures(v: SimpleNamespace) -> list[Future]:
    """Up to four futures, worst first. What the price already assumes is always one of them."""
    price, out = v.company.price, []
    if v.bank is not None:
        b = v.bank
        options = [("The market is right", b.implied_roe), ("Profits fall by a quarter", b.actual_roe * 0.75),
                   ("Profits stay as they are", b.actual_roe), ("Profits rise by a quarter", b.actual_roe * 1.25)]
        low, high, gap = 0.0, 0.40, 0.005

        def worth(rate):
            return max(b.book_per_share * engine.justified_price_to_book(rate, b.cost_of_equity, b.growth), 0.0)

        def words(rate):
            return f"earns {pct(rate)} a year on shareholders' money"
    elif v.result is not None:
        past, _ = past_growth(v.company)
        past = max(min(past if past is not None else 0.02, 0.20), -0.06)
        options = [("The market is right", v.implied), ("Growth stops", 0.0), ("The past repeats", past),
                   ("Better than the past", past + 0.04)]
        low, high, gap = -0.10, 0.30, 0.01
        words = moves

        def worth(rate):
            return max(engine.value_per_share(replace(v.inputs, growth=rate)), 0.0)
    else:
        return []
    for name, rate in options:
        if rate is None or not low <= rate <= high or any(abs(rate - f.rate) < gap for f in out):
            continue
        rate = round(rate, 3)       # what the slider can show
        out.append(Future(name, words(rate), rate, price if name == "The market is right" else worth(rate)))
    return sorted(out, key=lambda f: f.rate)


def believe(ticker: str, bank: bool, rate: float) -> None:
    """Move the main slider, so the whole page follows the chosen future."""
    st.session_state[f"{ticker}|bank|roe" if bank else slider_key(ticker, "growth")] = round(rate * 100, 1)


def summary(v: SimpleNamespace, note: str, story=None) -> str:
    """The view in plain words, built from the figures on the page."""
    c, money = v.company, v.money
    name = short_name(c.name)
    if v.bank is not None:
        mine, theirs, value = v.bank.roe, v.bank.implied_roe, v.bank.value
        market = f"the market expects it to earn {pct(theirs)} a year on shareholders' money. I expect {pct(mine)}."
        wrong = f"it earns {pct(theirs)} or less" if value >= c.price else f"it earns {pct(theirs)} or more"
    else:
        mine, theirs, value = v.inputs.growth, v.implied, max(v.result.value_per_share, 0.0)
        market = ("no growth rate explains the price." if theirs is None else
                  f"the market expects a future where cash flow {moves(theirs)}. ") + f"I think it {moves(mine)}."
        wrong = "" if theirs is None else (f"cash flow {moves(theirs)} or does worse" if value >= c.price else
                                           f"cash flow {moves(theirs)} or does better")
    look = verdict(value, c.price)
    if look == "fairly priced":
        first = f"I think {name} shares are fairly priced."
        last = "So I agree with the market: there is no bargain here, and nothing to avoid."
    else:
        first = f"I think {name} shares are {look}."
        last = f"I'm wrong if {wrong}." if wrong else ""
    parts = [first, f"At {money(c.price)}, {market} If I'm right, a share is worth about {money(value)}."]
    if note.strip():
        parts.append("My reason: " + note.strip())
    if story is not None:
        parts.append(f"In the news: {story.title} ({story.publisher}, {story.day}).")
    if last:
        parts.append(last)
    return "\n\n".join(parts)


def short_name(name: str) -> str:
    return data._search_name(name.split(" (")[0])


def saved_note(ticker: str) -> str:
    if not SHOW_VIEW:
        return ""
    state = st.session_state
    return state.get(f"{ticker}|note", state.get(f"{ticker}|note|kept", "")) or ""


def view_section(v: SimpleNamespace, stories: list) -> None:
    c, ticker, money = v.company, v.company.ticker, v.money
    options = futures(v)
    if not options:
        return
    bank = v.bank is not None
    current = v.bank.roe if bank else v.inputs.growth
    name = short_name(c.name)
    ui.section("view", "Your view", f"Do you agree with the market about {name}?")
    with st.container(key="viewpanel"):
        ui.panel_title("1. Which future do you believe?")
        for column, f in zip(st.columns(len(options)), options):
            chosen = abs(f.rate - current) < 0.0006
            look = verdict(f.value, c.price)
            with column, st.container(key=f"future_{'on' if chosen else 'off'}_{options.index(f)}"):
                st.html(f'<div class="future"><b>{html.escape(f.name)}</b>'
                        f'<p>{"The bank" if bank else "Cash flow"} {html.escape(f.what)}</p>'
                        f'<strong>{html.escape(money(f.value))}</strong><span>a share is worth, so today\'s '
                        f'{html.escape(money(c.price))} is {"a fair price" if look == "fairly priced" else look}</span></div>')
                st.button("Chosen" if chosen else "I believe this", key=f"{ticker}|future|{f.name}", width="stretch",
                          disabled=chosen, on_click=believe, args=(ticker, bank, f.rate))
        st.caption("Want a different number? Move the "
                   f"{'return on equity' if bank else 'growth'} slider at the top. Everything here follows it."
                   + ("" if bank else " The past means how fast sales have grown."))

        ui.panel_title("2. Why do you believe it?")
        if f"{ticker}|note" not in st.session_state and f"{ticker}|note|kept" in st.session_state:
            st.session_state[f"{ticker}|note"] = st.session_state[f"{ticker}|note|kept"]
        note = st.text_area("Your reason", key=f"{ticker}|note", max_chars=NOTE_LIMIT, label_visibility="collapsed",
                            placeholder="One or two sentences. For example: it is winning customers from its rivals, "
                                        "so sales should keep growing.")
        st.session_state[f"{ticker}|note|kept"] = note
        by_title = {s.title: s for s in stories}
        picked = st.selectbox("Add a headline that backs you up (optional)", list(by_title), index=None,
                              key=f"{ticker}|picked", placeholder="Choose a story from the news above") if by_title else None

        ui.panel_title("3. Your view, in plain words")
        st.code(summary(v, note, by_title.get(picked)), language=None, wrap_lines=True)
        if not note.strip():
            st.info("Add your reason in step 2. Without it, this is only the app's arithmetic.")
        st.caption("Copy it with the button in the corner. Your reason also goes into the PDF and the link you copy. "
                   "This is your opinion, not investment advice.")
