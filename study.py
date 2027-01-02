"""Was the market right? 128 large companies: the growth their prices bet on three years ago, and what happened.

The figures in assets/study.csv were worked out once, on 2 January 2027, with the same reverse cash flow
model the app uses. They don't update by themselves.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from statistics import median

import streamlit as st

import ui

BAND = 2.0            # points either way that still count as about right
TESTED = 145          # companies tried; the rest lacked figures or aren't valued by cash flow


@dataclass(frozen=True)
class Row:
    ticker: str
    name: str
    start: str
    bet: float                # growth the price assumed, % a year
    actual: float | None      # growth that followed; None if cash flow ended up negative
    change: float             # share price change since, %

    @property
    def verdict(self) -> str:
        if self.actual is None or self.actual < self.bet - BAND:
            return "hopeful"
        return "gloomy" if self.actual > self.bet + BAND else "right"


@st.cache_data(show_spinner=False)
def rows() -> list[Row]:
    with (Path(__file__).resolve().parent / "assets" / "study.csv").open(encoding="utf-8") as file:
        return [Row(r["ticker"], r["name"], r["start"], float(r["bet"]), float(r["actual"]) if r["actual"] else None,
                    (float(r["now"]) / float(r["then"]) - 1) * 100) for r in csv.DictReader(file)]


def growth(value: float) -> str:
    return f"{'−' if round(value, 1) < 0 else ''}{abs(value):.0f}%"


def page() -> None:
    ui.page_title("Was the market right?", "Every share price is a bet on the future. We went back about three years to see who won.")
    group = st.segmented_control("Companies", ["All", "UK", "US"], default="All", key="study_group", required=True,
                                 label_visibility="collapsed")
    found = [r for r in rows() if group not in ("UK", "US") or r.ticker.endswith(".L") == (group == "UK")]
    sets = {v: [r for r in found if r.verdict == v] for v in ("hopeful", "right", "gloomy")}
    bet, actual = median(r.bet for r in found), median(r.actual for r in found if r.actual is not None)
    with st.container(key="studypanel"):
        ui.study(group or "All", {
            "rows": [{"t": r.ticker, "n": r.name, "b": r.bet, "a": r.actual, "c": round(r.change), "v": r.verdict} for r in found],
            "before": f"{len(found)} companies. Each dot sits where its share price said cash flow was heading.",
            "after": [f"{len(sets['hopeful'])} of {len(found)}", " prices were too hopeful. The typical price was betting on "
                      f"{growth(bet)} growth a year. The typical company delivered {growth(actual)}."],
            "stats": [[{"hopeful": "Too hopeful", "right": "About right", "gloomy": "Too gloomy"}[v], f"{len(s)}",
                       f"shares typically {'up' if median(r.change for r in s) >= 0 else 'down'} "
                       f"{abs(median(r.change for r in s)):.0f}% since"] for v, s in sets.items()],
        })
    with st.expander("How it was done"):
        st.markdown(
            f"- **Who:** big names in the FTSE 100 and S&P 100. Of {TESTED} tried, {len(rows())} had the figures needed. Banks, insurers, "
            "phone networks, utilities and property are left out, because their cash flow doesn't show their worth.\n"
            "- **The bet:** DealLens took the share price from just after the oldest accounts Yahoo has, and worked out the "
            "growth in cash flow it assumed.\n"
            "- **What happened:** the yearly growth in cash flow from those accounts to the latest ones, usually three years.\n"
            f"- **About right** means within {BAND:.0f} points either way.\n"
            "- **The result held** with a wider band, with two-year averages, and with sales instead of cash flow. A lean this "
            "strong would turn up by luck about 3 times in 100.\n"
            "- Worked out on 2 January 2027 from Yahoo Finance. It doesn't update by itself.")
    with st.expander("Where it is weak"):
        st.markdown(
            "- It covers one three-year stretch. Another could look different.\n"
            "- It uses today's discount rates, not the ones from back then.\n"
            "- One odd year at the start or end can move a company a long way.\n"
            "- The price bets on five years and beyond, and only about three have passed.\n"
            "- Every company here is still large today. Ones that collapsed are missing, which probably makes the market look "
            "less hopeful than it was.")
