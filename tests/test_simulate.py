"""The simulation must be the same valuation, just many times over."""
from dataclasses import replace

import numpy as np
import pytest

import engine
import simulate
from tests.test_app import fake, open_app, page_text, slider  # noqa: F401

BASE = engine.Inputs(revenue=1000e6, margin=0.1, growth=0.05, wacc=0.09, terminal_growth=0.02, net_debt=300e6,
                     shares=200e6, other_claims=20e6)


@pytest.mark.parametrize("fade", [0, 1, 5])
def test_every_try_matches_the_model(fade):
    i = replace(BASE, fade_years=fade)
    d = {"growth": np.array([-0.05, 0.0, 0.08]), "margin": np.array([0.08, 0.1, 0.15]),
         "wacc": np.array([0.08, 0.1, 0.12]), "terminal": np.array([0.01, 0.02, 0.03])}
    values = simulate.dcf_values(i, d)
    for n in range(3):
        one = replace(i, growth=d["growth"][n], margin=d["margin"][n], wacc=d["wacc"][n], terminal_growth=d["terminal"][n])
        assert values[n] == pytest.approx(engine.value_per_share(one), rel=1e-12)


def test_bank_tries_match_the_model():
    d = {"roe": np.array([0.10, 0.14]), "coe": np.array([0.09, 0.11]), "terminal": np.array([0.02, 0.03])}
    values = simulate.bank_values(8.0, d)
    for n in range(2):
        assert values[n] == pytest.approx(8 * engine.justified_price_to_book(d["roe"][n], d["coe"][n], d["terminal"][n]))


def spreads():
    return {"growth": simulate.Spread("Growth", 0.05, 0.03, -0.3, 0.6, ""),
            "margin": simulate.Spread("Cash margin", 0.1, 0.01, 0, 1, ""),
            "wacc": simulate.Spread("Discount rate", 0.09, 0.01, 0.04, 0.3, ""),
            "terminal": simulate.Spread("Long-run growth", 0.02, 0.005, 0, 0.05, "")}


def test_no_doubt_gives_one_answer_and_more_doubt_spreads_it():
    def run(scale):
        d = simulate.draws(spreads(), scale)
        return simulate.outcome(simulate.dcf_values(BASE, d), d, spreads(), 5.5)
    sure = run(0.0001)
    assert sure.low == pytest.approx(engine.value_per_share(BASE), rel=1e-3) and sure.above == 1.0
    a, b = run(0.5), run(1.5)
    assert b.high - b.low > a.high - a.low and a.low < a.middle < a.high
    assert np.array_equal(run(1).values, run(1).values) and len(a.values) == 10_000


def test_wild_ranges_never_break():
    wild = {k: replace(s, miss=1.0) for k, s in spreads().items()}
    values = simulate.dcf_values(BASE, simulate.draws(wild, 1.5))
    assert np.isfinite(values).all() and values.min() >= 0


@pytest.mark.parametrize("ticker", ["DEMO", "ACME", "BANK.L"])
def test_section_shows(ticker):
    app = open_app(ticker)
    assert not app.exception and "10,000 futures" in page_text(app) and "Usual miss" in page_text(app)
    app.segmented_control(key=f"{ticker}|unsure").set_value("Very unsure").run()
    assert not app.exception


def test_dots_survive_packing():
    dots = np.array([0, 63, 64, 2047, simulate.SCALE, simulate.UNDER, simulate.OVER])
    text = simulate.packed(dots)
    back = [simulate.LETTERS.tolist().index(a) * 64 + simulate.LETTERS.tolist().index(b) for a, b in zip(text[::2], text[1::2])]
    assert back == dots.tolist()
