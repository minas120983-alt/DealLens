"""Buyout, scenarios, banks, commodities, look-back test, downloads, links, comparing and the watchlist."""
import io
import json
import shutil
import subprocess
from dataclasses import replace

import pytest

import data
import engine
import export
from tests import fake_yahoo
from tests.test_app import fake, open_app, page_text, slider  # noqa: F401  (fake is a fixture)

DEAL = engine.LboInputs(price=5.0, premium=0.2, shares=200, net_debt=300, other_claims=0, ebitda=180,
                        cash_flows=(100, 105, 110, 116, 122), growth=0.05, debt_multiple=5.0, interest_rate=0.09,
                        tax_rate=0.25, exit_multiple=8.0)


# ---- formulas ----
def test_lbo_by_hand():
    r = engine.lbo(DEAL)
    assert r.entry_value == pytest.approx(5 * 1.2 * 200 + 300)          # 1,500
    assert r.equity_in == pytest.approx(1500 * 1.02 - 900)              # 630
    debt = 900.0
    for flow in DEAL.cash_flows:
        debt = debt * (1 + 0.09 * 0.75) - flow
    assert r.net_debt_path[-1] == pytest.approx(debt)
    assert r.equity_out == pytest.approx(8 * 180 * 1.05 ** 5 - debt)
    assert r.irr == pytest.approx((r.equity_out / 630) ** 0.2 - 1)


def test_paying_the_ceiling_price_gives_exactly_the_target_return():
    ceiling = engine.lbo_price_for_return(DEAL, 0.20)
    assert engine.lbo(replace(DEAL, premium=ceiling / DEAL.price - 1)).irr == pytest.approx(0.20)


def test_lbo_with_too_much_debt_has_no_return():
    assert engine.lbo(replace(DEAL, debt_multiple=20)).irr is None


def test_implied_roe_undoes_price_to_book():
    ratio = engine.justified_price_to_book(0.12, 0.10, 0.02)
    assert ratio == pytest.approx(1.25)
    assert engine.implied_roe(ratio, 0.10, 0.02) == pytest.approx(0.12)


def test_implied_commodity_price_undoes_the_margin():
    margin = engine.margin_at_commodity_price(0.10, 60, 80, 1.5)
    assert margin == pytest.approx(0.0625)
    assert engine.implied_commodity_price(0.10, margin, 80, 1.5) == pytest.approx(60)


def test_weighted_value():
    assert engine.weighted_value([4, 6, 10], [25, 50, 25]) == pytest.approx(6.5)


def test_months_after_crosses_the_year():
    assert data.months_after("2025-12-31", 3) == "2026-03"
    assert data.months_after("2025-02-28", -2) == "2024-12"


# ---- on the page ----
def choose(app, name):
    ticker = app.query_params["t"]
    app.session_state[f"{ticker if isinstance(ticker, str) else ticker[0]}|tool"] = name
    app.run()
    assert not app.exception, app.exception
    return app


def test_scenarios_follow_the_sliders():
    app = open_app("DEMO")
    before = page_text(app)
    assert "Weighing all three cases" in before
    slider(app, "Growth").set_value(8.0).run()
    assert "Weighing all three cases" in page_text(app) and page_text(app) != before
    # Both cases are set against the base, so they move with it.
    cases = next(json.loads(e.proto.json) for e in app.get("bidi_component") if "Bear case" in e.proto.json)["stats"]
    assert "growth 4.0%" in cases[0]["note"] and "growth 12.0%" in cases[2]["note"]


def test_buyout_tool_and_its_bar():
    app = choose(open_app("DEMO"), "Buyout")
    text = page_text(app)
    assert "wanting 20% a year could pay up to" in text and "Buyout (LBO)" in text
    app.slider(key="DEMO|lbo|debt").set_value(8.0).run()
    assert not app.exception
    # The setting survives a visit to another tool.
    choose(app, "Bear, base, bull")
    choose(app, "Buyout")
    assert app.slider(key="DEMO|lbo|debt").value == 8.0


def test_look_back_tool():
    text = page_text(choose(open_app("DEMO"), "Was the market right?"))
    assert "In March 2023, at £4.40" in text and "the market was" in text
    assert "the market was" in page_text(choose(open_app("ACME"), "Was the market right?"))


def test_commodity_tool_only_for_producers():
    app = choose(open_app("MIXED.L"), "Brent oil price")
    assert "Brent oil today" in page_text(app)
    assert data.commodity_for(data.demo_company()) is None


def test_bank_is_valued_on_return_on_equity():
    app = open_app("BANK.L")
    text = page_text(app)
    assert "betting on a return on equity of" in text and "Price to book it deserves" in text
    before = text
    app.slider(key="BANK.L|bank|roe").set_value(20.0).run()
    assert not app.exception and page_text(app) != before


# ---- links ----
def link_query(app):
    part = next(json.loads(e.proto.json) for e in app.get("bidi_component") if '"query"' in e.proto.json)
    return part["query"]


def test_shared_link_reopens_the_same_view():
    from urllib.parse import parse_qsl
    app = open_app("DEMO")
    slider(app, "Growth").set_value(7.5).run()
    slider(app, "Discount").set_value(10.0).run()
    app.number_input(key="DEMO|fig|debt").set_value(500.0).run()
    query = dict(parse_qsl(link_query(app)))
    from streamlit.testing.v1 import AppTest
    from tests.test_app import APP
    other = AppTest.from_file(APP, default_timeout=60)
    for name, value in query.items():
        other.query_params[name] = value
    other.run()
    assert not other.exception
    assert slider(other, "Growth").value == 7.5 and slider(other, "Discount").value == 10.0
    assert other.number_input(key="DEMO|fig|debt").value == 500.0
    readouts = [json.loads(e.proto.json) for a in (app, other) for e in a.get("bidi_component") if '"gap"' in e.proto.json]
    assert readouts[0]["value"] == readouts[1]["value"]


@pytest.mark.parametrize("bad", ["abc", "nan", "inf", "-1e99", "999999"])
def test_nonsense_in_a_link_is_harmless(bad):
    from streamlit.testing.v1 import AppTest
    from tests.test_app import APP
    app = AppTest.from_file(APP, default_timeout=60)
    for name in ("g", "m", "r", "lt", "fade", "x_debt", "p"):
        app.query_params[name] = bad
    app.query_params["t"] = "DEMO"
    app.run()
    assert not app.exception


# ---- compare and watchlist ----
def visit(**params):
    from streamlit.testing.v1 import AppTest
    from tests.test_app import APP
    app = AppTest.from_file(APP, default_timeout=60)
    for name, value in params.items():
        app.query_params[name] = value
    app.run()
    assert not app.exception, app.exception
    return app


def test_compare_two_companies():
    app = visit(compare="ACME,PENCE.L")
    assert "has the higher bar" in page_text(app)
    assert "no cash flow comparison" in page_text(visit(compare="ACME,BANK.L"))
    assert "Type two companies" in page_text(visit(compare=""))


def test_compare_by_typing_names():
    app = visit(compare="ACME")
    app.text_input(key="side1").input("brightwell").run()
    assert not app.exception and "has the higher bar" in page_text(app)


def test_watchlist_ranks_and_survives_bad_tickers():
    app = visit(view="watchlist", w="ACME,PENCE.L,BANK.L,NOPE")
    assert "NOPE" in page_text(app)
    assert list(app.dataframe[0].value["Company"])[-1] == "Thameside Test Bank plc"


def test_add_to_watchlist_button():
    app = open_app("ACME")
    app.button(key="watch").click().run()
    assert not app.exception and app.query_params["w"] in ("ACME", ["ACME"])


# ---- downloads ----
@pytest.fixture
def views(monkeypatch):
    """Whatever the page hands to the download buttons."""
    seen = {}
    real = export.file_stem
    monkeypatch.setattr(export, "file_stem", lambda v: seen.__setitem__(v.company.ticker, v) or real(v))
    return seen


@pytest.mark.parametrize("ticker, fade", [("DEMO", 5), ("DEMO", 0), ("ACME", 5), ("MIXED.L", 3), ("BANK.L", 5)])
def test_excel_recalculates_to_the_same_figures(views, tmp_path, ticker, fade):
    openpyxl = pytest.importorskip("openpyxl")
    if not shutil.which("soffice"):
        pytest.skip("LibreOffice is needed to recalculate the workbook")
    app = open_app(ticker)
    if fade != 5:
        app.select_slider(key=f"{ticker}|fade").set_value(fade).run()
    written = export.excel_model(views[ticker])
    source = tmp_path / "model.xlsx"
    # Strip the stored values so the figures can only come from recalculation.
    book = openpyxl.load_workbook(io.BytesIO(written))
    book.save(source)
    subprocess.run(["soffice", "--headless", "--convert-to", "xlsx", "--outdir", str(tmp_path / "out"), str(source)],
                   check=True, capture_output=True, timeout=120)
    fresh = openpyxl.load_workbook(tmp_path / "out" / "model.xlsx", data_only=True)
    stored = openpyxl.load_workbook(io.BytesIO(written), data_only=True)
    checked = 0
    for sheet in book.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    a, b = fresh[sheet.title][cell.coordinate].value, stored[sheet.title][cell.coordinate].value
                    where = f"{sheet.title}!{cell.coordinate} {cell.value}"
                    if isinstance(b, str):
                        assert a == b, where
                    else:
                        assert a == pytest.approx(b, rel=1e-6, abs=1e-6), where
                    checked += 1
    assert checked > (8 if ticker == "BANK.L" else 150)


@pytest.mark.parametrize("ticker", ["DEMO", "ACME", "MIXED.L", "BANK.L"])
def test_downloads_are_made_when_pressed(monkeypatch, ticker):
    import streamlit as st
    files = {}
    monkeypatch.setattr(st, "download_button", lambda label, data, **k: files.__setitem__(k["key"], data()))
    open_app(ticker)
    assert files["xlsx"].startswith(b"PK") and files["pdf"].startswith(b"%PDF")
    assert files["pdf"].count(b"/Type /Page\n") == 1


def test_pdf_page_contents(views):
    open_app("DEMO")
    v = views["DEMO"]
    page = export.pdf_page(v, "At £5.50, a test verdict.", [("A", "£7.12", "note")] * 3,
                           [("Growth", "5.0%", "below 1.3%")] * 4, [("Debt", "£380.0m")] * 6)
    assert page.startswith(b"%PDF") and page.count(b"/Type /Page\n") == 1


def test_pdf_text_copes_with_any_name():
    assert export.plain("Škoda ₹5 東京") == "Skoda INR 5 ??"
