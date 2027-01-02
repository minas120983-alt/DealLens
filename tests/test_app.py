"""Runs the real app headlessly."""
import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import data
from tests import fake_yahoo

APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    for name in ("Ticker", "Search", "EquityQuery", "screen", "Industry"):
        monkeypatch.setattr(data.yf, name, getattr(fake_yahoo, name))
    monkeypatch.setattr(data, "_yahoo_json", fake_yahoo.public_reply)
    monkeypatch.setattr(data, "_refused_at", 0.0)
    data.st.cache_data.clear()
    yield
    data.st.cache_data.clear()


def open_app(ticker=None):
    app = AppTest.from_file(APP, default_timeout=60)
    if ticker:
        app.query_params["t"] = ticker
    app.run()
    assert not app.exception, app.exception
    return app


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for item in value.values() if isinstance(value, dict) else value:
            yield from strings(item)


def page_text(app):
    parts = [e.value for group in (app.markdown, app.warning, app.info, app.error, app.caption) for e in group]
    parts += [e.proto.body for e in app.get("html")]
    # The animated parts receive their words and figures as data.
    parts += [text for e in app.get("bidi_component") for text in strings(json.loads(e.proto.json))]
    return " ".join(parts)


def slider(app, label):
    return next(s for s in app.slider if s.label.startswith(label))


def test_landing_page():
    assert "betting on" in page_text(open_app())


def test_demo_company_headline_and_sliders():
    app = open_app("DEMO")
    text = page_text(app)
    assert "Every number here is invented" in text and "the market is betting" in text
    assert slider(app, "Growth").value == 5.0
    assert slider(app, "Discount").value == 9.0


def test_demo_with_no_fade_matches_the_worked_example():
    app = open_app("DEMO")
    app.select_slider(key="DEMO|fade").set_value(0).run()
    text = page_text(app)
    assert "£6.78" in text and "1.1% a year" in text and "73% of the value" in text


def test_sliders_update_results_and_reset():
    app = open_app("DEMO")
    before = page_text(app)
    slider(app, "Growth").set_value(0.0).run()
    after = page_text(app)
    assert after != before and "look <b>cheap</b>" not in after
    app.button(key="reset").click().run()
    assert slider(app, "Growth").value == 5.0


def test_typed_figures_override_downloaded_ones():
    app = open_app("DEMO")
    app.number_input(key="DEMO|fig|price").set_value(20.0).run()
    assert "look <b>expensive</b>" in page_text(app)


def test_live_company_loads_with_peers():
    app = open_app("ACME")
    assert "Acme Test Machines" in page_text(app)
    assert len(app.multiselect(key="ACME|peerbox").value) == 5


def test_search_opens_the_best_match():
    app = open_app()
    app.text_input(key="query").input("brightwell").run()
    assert app.query_params["t"] in ("PENCE.L", ["PENCE.L"])
    assert "£4.12" in page_text(app)


def test_search_with_no_match():
    app = open_app()
    app.text_input(key="query").input("zzzz").run()
    assert "No listed company matches" in page_text(app)


@pytest.mark.parametrize("ticker", ["MIXED.L", "PENCE.L"])
def test_other_currencies_load(ticker):
    assert "the market is betting" in page_text(open_app(ticker))


def test_bank_has_no_cash_flow_valuation():
    app = open_app("BANK.L")
    text = page_text(app)
    assert "valued by: return on shareholders" in text.lower() and "Lending money is" in text
    assert not [s for s in app.slider if s.label.startswith(('Cash margin', 'Growth', 'Discount'))]


def test_missing_figures_are_named_and_can_be_typed():
    app = open_app("GAPS")
    assert "didn't provide: total debt, cash" in page_text(app)
    app.number_input(key="GAPS|fig|debt").set_value(2500.0)
    app.number_input(key="GAPS|fig|cash").set_value(900.0).run()
    assert not app.exception
    assert "the market is betting" in page_text(app)


def test_negative_cash_flow_asks_for_a_margin():
    app = open_app("BURN")
    assert "losing money before interest" in page_text(app) and "times</b> its yearly sales" in page_text(app)
    app.pills(key="BURN|method").set_value("cash").run()
    assert "not been positive" in page_text(app)
    slider(app, "Cash margin").set_value(8.0).run()
    assert not app.exception and "the market is betting" in page_text(app)


def test_rate_limit_shows_message_and_demo_button():
    app = open_app("LIMIT")
    assert "limiting requests" in page_text(app)
    assert any("demo" in b.label for b in app.button)


@pytest.mark.parametrize("name, value", [("Discount rate", 5.0), ("Long-run growth", 4.0), ("Cash margin", 0.0),
                                         ("Growth a year", -10.0), ("Growth a year", 30.0)])
def test_slider_extremes_do_not_crash(name, value):
    app = open_app("DEMO")
    slider(app, name).set_value(value).run()
    assert not app.exception
    slider(app, "Long-run growth").set_value(4.0).run()
    assert not app.exception


def test_missing_figures_typed_one_at_a_time_are_all_kept():
    app = open_app("GAPS")
    app.number_input(key="GAPS|fig|debt").set_value(2500.0).run()
    app.number_input(key="GAPS|fig|cash").set_value(900.0).run()
    assert not app.exception
    assert "the market is betting" in page_text(app)
    slider(app, "Growth").set_value(6.0).run()
    assert "the market is betting" in page_text(app)


def test_reset_restores_demo_discount_rate_after_reruns():
    app = open_app("DEMO")
    slider(app, "Discount").set_value(12.0).run()
    app.button(key="reset").click().run()
    assert slider(app, "Discount").value == 9.0


def test_editing_the_discount_inputs_moves_the_discount_rate():
    app = open_app("ACME")
    before = slider(app, "Discount").value
    app.number_input(key="ACME|erp").set_value(8.0).run()
    assert slider(app, "Discount").value > before


def test_untouched_figures_follow_new_downloads(monkeypatch):
    app = open_app("ACME")
    monkeypatch.setitem(fake_yahoo.COMPANIES["ACME"], "currentPrice", 25.0)
    monkeypatch.setitem(fake_yahoo.COMPANIES["ACME"], "marketCap", 12_500_000_000)
    data.st.cache_data.clear()
    app.run()
    assert "$25.00" in page_text(app)


def test_changing_peers_reruns_cleanly():
    app = open_app("ACME")
    app.multiselect(key="ACME|peerbox").set_value(["PEER1", "PEER2"]).run()
    assert not app.exception
    assert "fewer than 3 usable peers" in page_text(app)


def test_bad_ticker_in_the_link_is_rejected():
    assert "isn't a ticker" in page_text(open_app("[X](HTTP://BAD)"))


def test_optional_switches():
    app = open_app("ACME")
    value = page_text(app)
    app.toggle(key="ACME|targets").set_value(True).run()
    assert not app.exception
    margin = slider(app, "Cash margin").value
    app.toggle(key="ACME|sbc").set_value(True).run()
    assert not app.exception and slider(app, "Cash margin").value < margin
    assert page_text(app) != value
