"""Every company gets the method that suits it, with a reason; rent and risk are treated properly."""
from dataclasses import replace

import pytest

import data
import engine
import method
from tests.test_app import fake, open_app, page_text, slider  # noqa: F401

M = 1e6


def company(industry="Grocery Stores", ticker="X.L", cash=1000, capex=300, **changes):
    years = [data.Year(str(y), 5000 * M, cash * M, capex * M) for y in range(2022, 2026)]
    base = dict(ticker=ticker, name="Test plc", industry=industry, price=5.0, shares=1000 * M, market_cap=5000 * M,
                revenue=5000 * M, ebitda=900 * M, net_income=400 * M, debt=2000 * M, cash=500 * M, book_equity=3000 * M,
                years=years)
    return data.Company(**{**base, **changes})


@pytest.mark.parametrize("given, best, words", [
    (dict(), "cash", "spends 30% of the cash"),
    (dict(industry="Telecom Services"), "ebitda", "phone and internet"),
    (dict(industry="Utilities - Regulated Electric", capex=1200), "ebitda", "always building"),
    (dict(capex=850), "ebitda", "85% of the cash"),
    (dict(cash=200, capex=300), "ebitda", "spent more cash than it earned"),
    (dict(ebitda=-10 * M), "sales", "losing money"),
    (dict(industry="Banks - Diversified"), "roe", "by lending"),
    (dict(industry="Insurance - Life"), "assets", "insurer"),
    (dict(industry="REIT - Retail"), "assets", "today's value"),
    (dict(industry="REIT - Retail", ticker="X"), "ebitda", "old purchase price"),
])
def test_each_kind_of_company_gets_its_method(given, best, words):
    order, why = method.preferred(company(**given))
    assert order[0] == best and words in why


def test_rent_is_a_cost_and_not_also_a_debt():
    assert engine.unlevered_fcf(1000, 300, 100, 0.25) == pytest.approx(775)
    assert engine.unlevered_fcf(1000, 300, 100, 0.25, lease_paid=60, lease_share=0.5) == pytest.approx(1000 - 300 - 60 + 37.5)
    # Interest shown outside operating cash flow: the rent part still has to come off.
    assert engine.unlevered_fcf(1000, 300, 100, 0.25, interest_in_operating=False, lease_paid=60,
                                lease_share=0.5) == pytest.approx(1000 - 300 - 60 - 37.5)
    assert data.debt_without_leases(company(leases=700 * M)) == 1300 * M
    assert data.debt_without_leases(company(leases=5000 * M)) == pytest.approx(200 * M)     # bad data can't go negative


def test_only_international_accounts_lose_rent_from_cash_flow():
    rows = {"income": {"2025-12-31": {"TotalRevenue": 100.0}}, "cashflow": {"2025-12-31": {"OperatingCashFlow": 20.0}},
            "balance": {"2025-12-31": {"TotalDebt": 50.0, "CapitalLeaseObligations": 30.0, "CurrentCapitalLeaseObligation": 4.0}}}
    assert data.build_years(rows, 2.0, True)[0].lease_paid == 8.0
    assert data.build_years(rows, 2.0, False)[0].lease_paid == 0.0
    assert data.follows_ifrs("TSCO.L") and not data.follows_ifrs("AAPL") and not data.follows_ifrs("7203.T")


def test_warning_only_when_the_answer_is_hard_to_believe():
    say = lambda v: f"£{v:.2f}"
    def made(cash, peers):
        return method.Choice("cash", "cash", "", {"cash": (cash, cash, cash), "ebitda": (peers, peers, peers)})
    assert method.warning(made(6, 5), 5, say) == ""
    assert "2.4 times today's price" in method.warning(made(12, 11), 5, say)
    assert "methods disagree" in method.warning(made(2, 6), 5, say)
    low = method.Choice("sales", "sales", "", {"sales": (2, 2, 2)}, 0.5)
    assert "less than half" in method.warning(low, 12.71, say)


@pytest.mark.parametrize("ticker, key", [("ACME", "ebitda"), ("BURN", "sales")])
def test_headline_and_side_panel_agree(ticker, key):
    import json
    app = open_app(ticker)
    app.pills(key=f"{ticker}|method").set_value(key).run()
    parts = [json.loads(e.proto.json) for e in app.get("bidi_component")]
    side = next(p["value"] for p in parts if "tone" in p)
    top = next(p["stats"][0]["value"] for p in parts if p.get("stats"))
    assert side == top


def test_method_can_be_switched_and_the_multiple_moved():
    app = open_app("ACME")
    assert "Valued by: future cash flows" in page_text(app)
    app.pills(key="ACME|method").set_value("ebitda").run()
    text = page_text(app)
    assert not app.exception and "You switched to" in text and "Similar companies sell for" in text
    assert 'id="prove"' not in text and 'id="futures"' not in text       # cash flow sections leave with the method
    slider(app, "EV/EBITDA it deserves").set_value(12.0).run()
    assert not app.exception and "You think 12.0 times is fair" in page_text(app)
    app.pills(key="ACME|method").set_value("cash").run()
    assert not app.exception and "the market is betting" in page_text(app)


def test_shared_link_keeps_the_method_and_ignores_nonsense():
    from streamlit.testing.v1 import AppTest
    from tests.test_app import APP
    from tests.test_extras import link_query
    app = open_app("ACME")
    app.pills(key="ACME|method").set_value("earnings").run()
    assert "by=earnings" in link_query(app)
    for by, words in (("earnings", "yearly net profit"), ("roe", "the market is betting"), ("junk", "the market is betting")):
        other = AppTest.from_file(APP, default_timeout=60)
        other.query_params["t"], other.query_params["by"] = "ACME", by
        other.run()
        assert not other.exception and words in page_text(other)


@pytest.mark.parametrize("ticker", ["ACME", "BURN", "BANK.L", "PENCE.L"])
def test_files_still_work_for_every_method(ticker):
    app = open_app(ticker)
    assert not app.exception
    for key in app.pills(key=f"{ticker}|method").options if any(p.key == f"{ticker}|method" for p in app.pills) else []:
        picked = next(k for k, name in method.NAMES.items() if name == key)
        app.pills(key=f"{ticker}|method").set_value(picked).run()
        assert not app.exception


def test_every_kind_of_company_has_someone_to_compare_with():
    for key, ticker in (("reit-diversified", "LAND.L"), ("insurance-diversified", "AV.L"), ("insurance-reinsurance", "X"),
                        ("reit-hotel-motel", "X"), ("utilities-renewable", "X")):
        assert len(data.built_in_peers(ticker, "", key)) >= 3, key
    assert data.built_in_peers("X", "", "something-new") == []


def test_no_peers_says_so_plainly(monkeypatch):
    monkeypatch.setattr(data, "suggest_peers", lambda *a: [])
    monkeypatch.setitem(__import__("tests.fake_yahoo", fromlist=["x"]).COMPANIES["BANK.L"], "industry", "REIT - Diversified")
    app = open_app("BANK.L")
    assert not app.exception and "Not valued yet" in page_text(app)
