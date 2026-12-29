import pytest

import data
from tests import fake_yahoo


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    for name in ("Ticker", "Search", "EquityQuery", "screen", "Industry"):
        monkeypatch.setattr(data.yf, name, getattr(fake_yahoo, name))
    monkeypatch.setattr(data, "_yahoo_json", fake_yahoo.public_reply)
    monkeypatch.setattr(data, "_refused_at", 0.0)
    data.st.cache_data.clear()
    yield
    data.st.cache_data.clear()


def test_london_prices_are_converted_from_pence():
    c = data.load_company("PENCE.L")
    assert (c.currency, c.price) == ("GBP", pytest.approx(4.12))
    assert c.low_52w == pytest.approx(3.30)
    assert c.target_mean == pytest.approx(4.70)
    assert c.market_cap == pytest.approx(4120e6)
    assert c.revenue == pytest.approx(6000e6)


@pytest.mark.parametrize("code, expected", [("GBp", ("GBP", 100)), ("ILA", ("ILS", 100)),
                                            ("ZAc", ("ZAR", 100)), ("KWF", ("KWD", 1000)), ("USD", ("USD", 1))])
def test_subunit_currencies(code, expected):
    assert data.major_currency(code) == expected


def test_accounts_in_another_currency_are_converted():
    c = data.load_company("MIXED.L")
    assert (c.report_currency, c.currency, c.fx_rate) == ("USD", "GBP", 0.8)
    assert c.revenue == pytest.approx(4800e6)
    assert c.debt == pytest.approx(1200e6)
    assert c.years[-1].operating_cash_flow == pytest.approx(448e6)
    assert any("Converted" in note for note in c.notes)


def test_market_value_quoted_in_pence_does_not_inflate_shares():
    info = {"sharesOutstanding": 1000, "marketCap": 412_000}
    assert data.share_count(info, 4.12) == pytest.approx(1000)


def test_multiple_share_classes_follow_market_value():
    assert data.share_count({"sharesOutstanding": 500, "marketCap": 20_000}, 20.0) == pytest.approx(1000)


def test_interest_shown_under_financing_is_not_added_back():
    statements = {"income": {"2025-12-31": {"TotalRevenue": 100.0, "InterestExpense": 5.0}},
                  "cashflow": {"2025-12-31": {"OperatingCashFlow": 20.0, "CapitalExpenditure": -5.0,
                                              "InterestPaidCFF": -5.0}}}
    assert data.build_years(statements, 1.0)[0].interest_in_operating is False


@pytest.mark.parametrize("industry, blocked", [
    ("Banks—Diversified", True), ("Insurance—Life", True), ("REIT—Retail", True), ("Capital Markets", True),
    ("Insurance Brokers", False), ("Grocery Stores", False), ("Credit Services", False)])
def test_dcf_is_switched_off_for_financials(industry, blocked):
    company = data.Company(ticker="X", name="X", industry=industry)
    assert (data.dcf_block_reason(company) is not None) is blocked


def test_missing_figures_stay_missing():
    c = data.load_company("GAPS")
    assert c.debt is None and c.cash is None


def test_rate_limit_has_a_clear_message():
    with pytest.raises(data.RateLimited, match="limiting requests"):
        data.load_company("LIMIT")


def test_unknown_ticker():
    with pytest.raises(data.NotFound):
        data.load_company("NOPE")


def test_search_puts_exact_ticker_first():
    assert data.search("acme")[0]["ticker"] == "ACME"


def test_peer_ratios_are_calculated_from_parts():
    peer = data.load_peer("PEER1", "USD")
    assert peer.enterprise_value == pytest.approx(9000e6 + 2500e6 - 900e6)
    converted = data.load_peer("PEER1", "GBP")
    assert converted.enterprise_value / converted.ebitda == pytest.approx(peer.enterprise_value / peer.ebitda)


def test_suggested_peers_exclude_the_company_itself():
    peers = data.suggest_peers("ACME", "Acme Test Machines Inc", "Specialty Industrial Machinery", "key", 1e10)
    assert len(peers) == 5 and "ACME" not in peers


def test_london_peer_list_skips_foreign_cross_listings():
    home = [{"symbol": "0ABC.L", "longName": "Foreign Line"}, {"symbol": "HOME.L", "longName": "Home Co plc"},
            {"symbol": "TWIN.L", "longName": "Subject plc"}]
    assert data.pick_peers("Subject PLC", "SUBJ.L", None, home, []) == ["HOME.L"]


def test_demo_company_is_labelled_made_up():
    demo = data.demo_company()
    assert demo.is_demo and "made-up" in demo.name
    assert demo.debt - demo.cash == pytest.approx(300e6)


def test_refused_accounts_give_a_message_and_are_not_cached(monkeypatch):
    class Empty(fake_yahoo.Ticker):
        def get_income_stmt(self, freq="yearly"):
            return None
        get_cash_flow = get_balance_sheet = get_income_stmt

    monkeypatch.setattr(data.yf, "Ticker", Empty)
    with pytest.raises(data.DataError, match="didn't return any accounts"):
        data.fetch_statements("ACME")
    monkeypatch.setattr(data.yf, "Ticker", fake_yahoo.Ticker)
    assert data.fetch_statements("ACME")["income"]


def test_partial_accounts_are_used_but_fetched_again(monkeypatch):
    partial = data.fetch_statements("GAPS")
    assert partial["income"] and not partial["balance"]
    monkeypatch.setitem(fake_yahoo.COMPANIES, "GAPS", fake_yahoo.COMPANIES["ACME"])
    monkeypatch.setattr(fake_yahoo.Ticker, "get_balance_sheet", fake_yahoo.Ticker.get_income_stmt)
    assert data.fetch_statements("GAPS")["balance"]


# ---- the second route: yfinance is refused a token and returns an empty record ----
@pytest.fixture
def refused(monkeypatch):
    class Refused(fake_yahoo.Ticker):
        info = {}

        def history(self, period="5d"):
            raise ConnectionError("Invalid Crumb")

    monkeypatch.setattr(data.yf, "Ticker", Refused)


def test_refused_token_uses_public_addresses(refused):
    c = data.load_company("REAL.L")
    assert (c.currency, c.price) == ("GBP", pytest.approx(5.292))
    assert c.name == "Realistic Test Grocers plc" and c.industry == "Grocery Stores"
    assert c.revenue == pytest.approx(75_029e6)
    assert c.ebitda == pytest.approx(3_293e6 + 1_969e6)      # EBIT + depreciation
    assert c.shares == pytest.approx(6_228_724_955)
    assert [y.label for y in c.years] == ["2025", "2026"]
    assert c.years[-1].operating_cash_flow == pytest.approx(3_906e6)


def test_us_receipt_counts_receipts_not_ordinary_shares(refused):
    c = data.load_company("ADR")
    assert c.shares == pytest.approx(5_699_084_708 / 2)


def test_beta_is_measured_when_yahoo_gives_none(refused):
    c = data.load_company("REAL.L")
    assert c.beta == pytest.approx(0.5, abs=0.01)
    assert c.beta_source != "Yahoo"


def test_refused_screener_still_gives_peers(refused):
    data.fetch_info("REAL.L")
    peers = data.suggest_peers("TSCO.L", "Tesco PLC", "Grocery Stores", "grocery-stores", 1e10)
    assert "SBRY.L" in peers and "TSCO.L" not in peers


@pytest.mark.parametrize("ordinary, average, expected", [
    (25_932e6, 5_186e6, 25_932e6 / 5), (17_148e6, 3_509e6, 17_148e6 / 5), (1_418_900, 2_157_333_421, 1_418_900 * 1520),
    (14_532e6, 14_720e6, 14_532e6)])
def test_share_units(ordinary, average, expected):
    accounts = {"annualOrdinarySharesNumber": [("2025-12-31", ordinary, "USD")],
                "annualDilutedAverageShares": [("2025-12-31", average, "USD")]}
    assert data._listed_shares(accounts) == pytest.approx(expected, rel=0.02)
