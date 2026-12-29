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
                            "MinorityInterest": [0.0] * 4})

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
