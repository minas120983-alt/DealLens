"""Monte Carlo: the same valuation tried 10,000 times with slightly different assumptions."""
from __future__ import annotations

import html
from dataclasses import dataclass
from types import SimpleNamespace

import numpy as np
import streamlit as st

import engine
import ui
from assumptions import yearly_cash_flows
from formats import pct

TRIES = 10_000
LEVELS = {"Fairly sure": 0.5, "Normal": 1.0, "Very unsure": 1.5}


@dataclass(frozen=True)
class Spread:
    """One assumption: its middle, its usual miss (one standard deviation), and hard limits."""
    label: str
    middle: float
    miss: float
    low: float
    high: float
    source: str


@dataclass(frozen=True)
class Outcome:
    values: np.ndarray            # value per share in each try
    above: float                  # portion of tries worth more than today's price
    low: float                    # 10th percentile
    middle: float                 # median
    high: float                   # 90th percentile
    biggest: str                  # the assumption that explains most of the spread


# --------------------------------------------------------------------------
# The maths
# --------------------------------------------------------------------------
def draws(spreads: dict[str, Spread], scale: float, tries: int = TRIES) -> dict[str, np.ndarray]:
    """Bell-curve draws, each assumption on its own. The fixed seed gives the same futures every time."""
    chance = np.random.default_rng(2027)
    return {key: np.clip(s.middle + s.miss * scale * chance.standard_normal(tries), s.low, s.high)
            for key, s in spreads.items()}


def dcf_values(i: engine.Inputs, d: dict[str, np.ndarray]) -> np.ndarray:
    """engine.dcf for many sets of assumptions at once. Shareholders can't lose more than everything."""
    growth, wacc = d["growth"], d["wacc"]
    terminal = np.minimum(d["terminal"], wacc - 0.02)
    flow, total = i.revenue * d["margin"], 0.0
    for year in range(1, i.years + i.fade_years + 1):
        step = max(year - i.years, 0)
        rate = growth + (terminal - growth) * step / i.fade_years if step else growth
        flow = flow * (1 + rate)
        total = total + flow / (1 + wacc) ** year
    end = flow * (1 + terminal) / (wacc - terminal) / (1 + wacc) ** (i.years + i.fade_years)
    return np.maximum((total + end - i.net_debt - i.other_claims) / i.shares, 0.0)


def bank_values(book_per_share: float, d: dict[str, np.ndarray]) -> np.ndarray:
    growth = np.minimum(d["terminal"], d["coe"] - 0.02)
    return np.maximum(book_per_share * (d["roe"] - growth) / (d["coe"] - growth), 0.0)


def outcome(values: np.ndarray, d: dict[str, np.ndarray], spreads: dict[str, Spread], price: float) -> Outcome:
    low, middle, high = np.percentile(values, [10, 50, 90])
    order = np.argsort(np.argsort(values))
    pull = {key: abs(np.corrcoef(np.argsort(np.argsort(x)), order)[0, 1]) for key, x in d.items()}
    return Outcome(values, float(np.mean(values > price)), float(low), float(middle), float(high),
                   spreads[max(pull, key=pull.get)].label)


# --------------------------------------------------------------------------
# How far each assumption may miss
# --------------------------------------------------------------------------
def spreads_for(v: SimpleNamespace) -> dict[str, Spread]:
    guess = "Estimate"
    if v.choice.key == "roe":
        b = v.bank
        return {
            "roe": Spread("Return on equity", b.roe, engine.clamp(0.15 * abs(b.roe), 0.01, 0.04), 0.0, 0.60,
                          "Estimate: 15% of the figure itself"),
            "coe": Spread("Cost of equity", b.cost_of_equity, 0.01, 0.04, 0.30, guess),
            "terminal": Spread("Long-run growth", b.growth, 0.005, 0.0, 0.05, guess),
        }
    i = v.inputs
    subtract_pay = st.session_state.get(f"{v.company.ticker}|sbc", False)
    _, flows, revenues = yearly_cash_flows(v.company, subtract_pay)
    steps = [b / a - 1 for a, b in zip(revenues, revenues[1:]) if a > 0]
    margins = [f / r for f, r in zip(flows, revenues) if r > 0][-4:]

    def measured(numbers, low, high):
        """How much past years varied, kept inside sensible limits because there are so few of them."""
        if len(numbers) < 3:
            return low, "Estimate: not enough past years"
        raw = float(np.std(numbers, ddof=1))
        used = engine.clamp(raw, low, high)
        return used, "How much past years varied" + ("" if used == raw else ", kept within estimated limits")

    growth, growth_from = measured(steps, 0.02, 0.08)
    margin, margin_from = measured(margins, 0.10 * i.margin, 0.40 * i.margin)
    return {
        "growth": Spread("Growth", i.growth, growth, -0.30, 0.60, growth_from),
        "margin": Spread("Cash margin", i.margin, margin, 0.0, 1.0, margin_from),
        "wacc": Spread("Discount rate", i.wacc, 0.01, 0.04, 0.30, guess),
        "terminal": Spread("Long-run growth", i.terminal_growth, 0.005, 0.0, 0.05, guess),
    }


# --------------------------------------------------------------------------
# The section
# --------------------------------------------------------------------------
SCALE, UNDER, OVER = 4093, 4094, 4095      # positions along the chart, then two marks for "off the edge"
LETTERS = np.array(list("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"))


def packed(dots: np.ndarray) -> str:
    """Two letters a dot. Less than half the size of a list of numbers, so sliders stay quick on slow wifi."""
    return "".join(np.stack([LETTERS[dots // 64], LETTERS[dots % 64]], axis=1).ravel())


def section(v: SimpleNamespace) -> None:
    if v.choice.key not in ("cash", "roe") or (v.choice.key == "cash" and v.result is None):
        return
    c, money, ticker = v.company, v.money, v.company.ticker
    ui.section("futures", "10,000 futures", "A Monte Carlo simulation: your guess, tried 10,000 ways.")
    with st.container(key="futurespanel"):
        level = st.segmented_control("How sure are you of your assumptions?", list(LEVELS), default="Normal",
                                     key=f"{ticker}|unsure", required=True)
        scale = LEVELS.get(level, 1.0)
        spreads = spreads_for(v)
        d = draws(spreads, scale)
        values = bank_values(v.bank.book_per_share, d) if v.choice.key == "roe" else dcf_values(v.inputs, d)
        o = outcome(values, d, spreads, c.price)
        # Show nearly every try. Far-off ones are left off the chart but still counted in every figure.
        end = max(float(np.percentile(values, 99.5)), c.price * 1.25)
        start = max(min(float(np.percentile(values, 0.5)), c.price * 0.75) - 0.03 * end, 0.0)
        dots = np.floor((values - start) / (end - start) * SCALE)
        dots = np.where(values > end, OVER, np.where(values < start, UNDER, dots)).astype(int)
        missing = int(np.sum(dots > SCALE))
        ui.futures(ticker, {
            "dots": packed(dots),
            "price": (c.price - start) / (end - start) * SCALE, "price_text": money(c.price),
            "ticks": [{"at": (t - start) / (end - start), "text": ui.short_money(money(t))}
                      for t in ui.axis(start, end)],
            "above": o.above,
            "stats": [["Bad case", money(o.low), "1 in 10 futures is worse"],
                      ["Middle", money(o.middle), "half are worse, half are better"],
                      ["Good case", money(o.high), "1 in 10 futures is better"]],
            "biggest": f"{o.biggest} makes the most difference to the answer." + (
                f" {missing} far-off futures don't fit on the chart, but they are counted." if missing else ""),
        })
        with st.expander("What changes in each try"):
            rows = "".join(
                f"<tr><td>{html.escape(s.label)}</td><td>{pct(s.middle)}</td><td>± {s.miss * scale * 100:.1f} points</td>"
                f"<td>{html.escape(s.source)}</td></tr>" for s in spreads.values())
            st.html('<table class="tries"><tr><th>Assumption</th><th>Yours</th><th>Usual miss</th>'
                    f'<th>Where the miss comes from</th></tr>{rows}</table>')
            st.caption("About two in three tries land within the usual miss. Each assumption moves on its own. "
                       "Your sliders set the middle.")
        st.caption("This is not the real chance of making money. It shows how often your own assumptions, give or "
                   "take, beat today's price.")
