"""A stand-in for the yfinance library so data handling can be tested with no connection.

All companies and figures here are invented. The shapes (field names, pence quoting, mixed
currencies) copy what yfinance returns.
"""
import pandas as pd
from yfinance.exceptions import YFRateLimitError

M = 1_000_000
YEARS = ["2022-12-31", "2023-12-31", "2024-12-31", "2025-12-31"]


def _info(name, **changes):
    base = {"longName": name, "currency": "USD", "financialCurrency": "USD", "currentPrice": 20.0,
            "sharesOutstanding": 500 * M, "marketCap": 10_000 * M, "beta": 1.1, "sector": "Industrials",
            "industry": "Specialty Industrial Machinery", "industryKey": "specialty-industrial-machinery",
            "fullExchangeName": "NYSE", "totalRevenue": 8000 * M, "ebitda": 1400 * M,
            "netIncomeToCommon": 700 * M, "totalDebt": 2500 * M, "totalCash": 900 * M,
            "fiftyTwoWeekLow": 16.0, "fiftyTwoWeekHigh": 24.0, "targetLowPrice": 18.0,
            "targetMeanPrice": 23.0, "targetHighPrice": 29.0, "numberOfAnalystOpinions": 12}
    base.update(changes)
    return base


PENCE = dict(currency="GBp", currentPrice=412.0, sharesOutstanding=1000 * M, marketCap=4120 * M,
             fiftyTwoWeekLow=330.0, fiftyTwoWeekHigh=455.0, targetLowPrice=380.0, targetMeanPrice=470.0,
             targetHighPrice=540.0, fullExchangeName="LSE", totalRevenue=6000 * M, ebitda=800 * M,
             netIncomeToCommon=330 * M, totalDebt=1500 * M, totalCash=400 * M)

COMPANIES = {
    "ACME": _info("Acme Test Machines Inc"),
    "PENCE.L": _info("Brightwell Test Grocers plc", financialCurrency="GBP", industry="Grocery Stores", **PENCE),
    "MIXED.L": _info("Northsea Test Energy plc", financialCurrency="USD", industry="Oil & Gas Integrated", **PENCE),
    "BANK.L": _info("Thameside Test Bank plc", financialCurrency="GBP", industry="Banks—Diversified",
                    sector="Financial Services", **PENCE),
    "GAPS": _info("Gappy Test Holdings", totalDebt=None, totalCash=None),
    "BURN": _info("Cashburn Test Labs", ebitda=-50 * M, netIncomeToCommon=-90 * M),
}
for n, (cap, ebitda, income) in enumerate(((9000, 1200, 620), (12000, 1350, 760), (7000, 1050, 500),
                                           (15000, 1600, 900), (8000, 900, 430)), start=1):
    COMPANIES[f"PEER{n}"] = _info(f"Testpeer {n} Corp", marketCap=cap * M, currentPrice=cap / 500,
                                  ebitda=ebitda * M, netIncomeToCommon=income * M)


class Ticker:
    def __init__(self, symbol):
        self.symbol = symbol

    def _check(self):
        if self.symbol == "LIMIT":
            raise YFRateLimitError()

    @property
    def info(self):
        self._check()
        return dict(COMPANIES.get(self.symbol, {}))

    def _table(self, rows):
        return pd.DataFrame(rows, index=YEARS).T

    def get_income_stmt(self, freq="yearly"):
        revenue = [6400, 6900, 7400, 8000] if self.symbol not in ("PENCE.L", "MIXED.L", "BANK.L") \
            else [5400, 5600, 5800, 6000]
        return self._table({"TotalRevenue": [r * M for r in revenue], "InterestExpense": [120 * M] * 4,
                            "TaxRateForCalcs": [0.25] * 4, "EBITDA": [r * 0.15 * M for r in revenue],
                            "NetIncomeCommonStockholders": [r * 0.08 * M for r in revenue]})

    def get_cash_flow(self, freq="yearly"):
        sign = -1 if self.symbol == "BURN" else 1
        base = [800, 870, 930, 1010] if self.symbol not in ("PENCE.L", "MIXED.L", "BANK.L") \
            else [500, 520, 540, 560]
        return self._table({"OperatingCashFlow": [sign * v * M for v in base],
                            "CapitalExpenditure": [-v * 0.35 * M for v in base],
                            "StockBasedCompensation": [30 * M] * 4})

    def get_balance_sheet(self, freq="yearly"):
        if self.symbol == "GAPS":
            return pd.DataFrame()
        info = COMPANIES.get(self.symbol, {})
        return self._table({"TotalDebt": [info.get("totalDebt")] * 4,
                            "CashCashEquivalentsAndShortTermInvestments": [info.get("totalCash")] * 4,
                            "MinorityInterest": [0.0] * 4, "CommonStockEquity": [3000 * M] * 4,
                            "OrdinarySharesNumber": [520 * M, 515 * M, 508 * M, 500 * M]})

    def history(self, period="5d"):
        rates = {"USDGBP=X": 0.8, "GBPUSD=X": 1.25, "^TNX": 5.06}
        if self.symbol not in rates:
            return pd.DataFrame({"Close": []})
        return pd.DataFrame({"Close": [rates[self.symbol]]})


class Search:
    def __init__(self, query, **_):
        words = query.lower()
        self.quotes = [{"symbol": s, "longname": i["longName"], "exchDisp": i["fullExchangeName"],
                        "exchange": "NYQ", "quoteType": "EQUITY"}
                       for s, i in COMPANIES.items() if words in s.lower() or words in i["longName"].lower()]


class EquityQuery:
    def __init__(self, operator, operand):
        self.operator, self.operand = operator, operand


def screen(query, **_):
    return {"quotes": [{"symbol": f"PEER{n}", "longName": f"Testpeer {n} Corp", "exchange": "NYQ",
                        "marketCap": COMPANIES[f"PEER{n}"]["marketCap"]} for n in range(1, 6)]}


class Industry:
    def __init__(self, key):
        self.top_companies = pd.DataFrame({"name": []})


# ---- Yahoo's public addresses, for when yfinance is refused a token ----
_PUBLIC = {
    "REAL.L": ({"regularMarketPrice": 529.2, "currency": "GBp", "longName": "Realistic Test Grocers plc",
                "fullExchangeName": "LSE", "fiftyTwoWeekLow": 411.7, "fiftyTwoWeekHigh": 622.5}, "Grocery Stores", "GBP", {
        "EQ2CG_12M": {"2025-02-28": 69_000 * M, "2026-02-28": 73_712 * M}, "EQ2CG_TTM": {"2026-08-31": 75_029 * M},
        "trailingEBIT": {"2026-08-31": 3_293 * M}, "trailingReconciledDepreciation": {"2026-08-31": 1_969 * M},
        "annualOperatingCashFlow": {"2025-02-28": 3_500 * M, "2026-02-28": 3_906 * M},
        "annualCapitalExpenditure": {"2025-02-28": -1_300 * M, "2026-02-28": -1_400 * M},
        "quarterlyTotalDebt": {"2026-08-31": 14_000 * M}, "quarterlyCashAndCashEquivalents": {"2026-08-31": 2_000 * M},
        "quarterlyOrdinarySharesNumber": {"2026-08-31": 6_228_724_955},
        "annualOrdinarySharesNumber": {"2026-02-28": 6_400 * M}, "EQAFC_12M": {"2026-02-28": 6_606 * M}}),
    "ADR": ({"regularMarketPrice": 99.5, "currency": "USD", "longName": "Receipt Test Energy plc",
             "fullExchangeName": "NYSE"}, "Oil & Gas Integrated", "USD", {
        "EQ2CG_12M": {"2025-12-31": 266_886 * M}, "annualOperatingCashFlow": {"2025-12-31": 42_863 * M},
        "quarterlyOrdinarySharesNumber": {"2026-09-30": 5_699_084_708},
        "annualOrdinarySharesNumber": {"2025-12-31": 5_689 * M}, "EQAFC_12M": {"2025-12-31": 2_974 * M}}),
}


def public_reply(path, **params):
    import data
    if "/chart/" in path:
        symbol = path.rsplit("/", 1)[1]
        if symbol == "LIMIT":
            raise data.RateLimited("Yahoo Finance is limiting requests from this server.")
        if params.get("range") == "5y":
            half = 0.5 if symbol not in ("^GSPC", "^FTAS") else 1.0
            closes = [100.0]
            for n in range(59):
                closes.append(closes[-1] * (1 + half * (0.03 if n % 2 else -0.02)))
            stamps = [int(pd.Timestamp(year=2022 + n // 12, month=n % 12 + 1, day=1).timestamp()) for n in range(60)]
            return {"chart": {"result": [{"meta": {}, "timestamp": stamps,
                                          "indicators": {"adjclose": [{"adjclose": closes}],
                                                         "quote": [{"close": closes}]}}]}}
        if symbol not in _PUBLIC:
            raise data.NotFound("no such listing")
        return {"chart": {"result": [{"meta": _PUBLIC[symbol][0]}]}}
    if "/search" in path and "newsCount" in params and params["newsCount"]:
        now = int(pd.Timestamp.now("UTC").timestamp())
        if "Cashburn" in params["q"]:
            raise data.DataError("refused")
        return {"news": [
            {"title": f"{params['q']} tip", "publisher": "Motley Fool", "link": "https://example.com/tip", "providerPublishTime": now - 3600},
            {"title": f"{params['q']} makes <b>news</b>", "publisher": "Reuters", "link": "https://example.com/a", "providerPublishTime": now - 7200},
            {"title": "Shared story", "publisher": "Small Site", "link": "https://example.com/b", "providerPublishTime": now - 9000},
            {"title": "Old story", "publisher": "Reuters", "link": "https://example.com/c", "providerPublishTime": now - 90 * 86400},
            {"title": "Bad link", "publisher": "Reuters", "link": "javascript:alert(1)", "providerPublishTime": now}]}
    if "/search" in path:
        return {"quotes": [{"symbol": s, "longname": v[0]["longName"], "industry": v[1], "quoteType": "EQUITY"}
                           for s, v in _PUBLIC.items() if s == params["q"]]}
    symbol = path.rsplit("/", 1)[1]
    _, _, currency, rows = _PUBLIC[symbol]
    return {"timeseries": {"result": [
        {"meta": {"type": [name]}, name: [{"asOfDate": d, "currencyCode": currency,
                                           ("restatedValue" if name.startswith("EQ") else "reportedValue"): {"raw": v}}
                                          for d, v in points.items()]}
        for name, points in rows.items()]}}
