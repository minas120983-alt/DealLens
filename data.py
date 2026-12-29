"""Everything that touches Yahoo Finance: search, download, caching, currencies and fallbacks."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import streamlit as st
import yfinance as yf

PRICE_TTL = 15 * 60
ACCOUNTS_TTL = 12 * 60 * 60

# Damodaran implied equity risk premium, 1 December 2026.
ERP = 0.0462
ERP_SOURCE = "Damodaran implied ERP, 1 December 2026"

# 10-year government bond yields, approximate, late 2026. HKD is an estimate (the US figure).
# All editable in the app.
RISK_FREE = {
    "USD": 0.0505, "GBP": 0.0505, "EUR": 0.0327, "JPY": 0.0270, "CHF": 0.0055,
    "CAD": 0.0370, "AUD": 0.0480, "INR": 0.0730, "SEK": 0.0293, "HKD": 0.0505,
}

# Currencies Yahoo quotes in hundredths (or thousandths) of the main unit.
SUBUNITS = {"GBp": ("GBP", 100), "GBX": ("GBP", 100), "ILA": ("ILS", 100), "ILa": ("ILS", 100),
            "ZAc": ("ZAR", 100), "ZAC": ("ZAR", 100), "KWF": ("KWD", 1000)}

REGION_BY_SUFFIX = {"": "us", "L": "gb", "DE": "de", "F": "de", "PA": "fr", "AS": "nl", "MI": "it",
                    "MC": "es", "SW": "ch", "ST": "se", "TO": "ca", "AX": "au", "HK": "hk", "NS": "in",
                    "BO": "in", "T": "jp", "TA": "il", "JO": "za", "CO": "dk", "OL": "no", "HE": "fi",
                    "BR": "be", "LS": "pt", "IR": "ie", "SI": "sg", "KW": "kw", "SR": "sa"}

_OTC_EXCHANGES = {"PNK", "OQB", "OQX", "OEM", "OGM"}


class DataError(Exception):
    """A problem worth showing the user in plain words."""


class RateLimited(DataError):
    pass


class NotFound(DataError):
    pass


def _translate(error: Exception) -> DataError:
    text = f"{type(error).__name__} {error}"
    if "RateLimit" in text or "Too Many Requests" in text or "429" in text:
        return RateLimited("Yahoo Finance is limiting requests from this server. Wait a minute and try again.")
    return DataError("Could not reach Yahoo Finance. Check the connection and try again.")


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def major_currency(code: str | None) -> tuple[str, int]:
    """('GBp') -> ('GBP', 100): the main currency and what to divide quoted prices by."""
    if not code:
        return "USD", 1
    if code in SUBUNITS:
        return SUBUNITS[code]
    return code.upper(), 1


def suffix_of(ticker: str) -> str:
    return ticker.rsplit(".", 1)[1].upper() if "." in ticker else ""


# --------------------------------------------------------------------------
# Objects handed to the interface. All money is in the price currency.
# --------------------------------------------------------------------------
@dataclass
class Year:
    label: str
    revenue: float | None = None
    operating_cash_flow: float | None = None
    capex: float | None = None
    interest: float = 0.0
    tax_rate: float = 0.25
    share_based_pay: float = 0.0
    interest_in_operating: bool = True


@dataclass
class Company:
    ticker: str
    name: str
    exchange: str = ""
    sector: str = ""
    industry: str = ""
    industry_key: str = ""
    currency: str = "USD"
    report_currency: str = "USD"
    fx_rate: float = 1.0                 # 1 report-currency unit in price-currency units
    price: float | None = None
    shares: float | None = None
    beta: float | None = None
    market_cap: float | None = None
    revenue: float | None = None         # latest twelve months
    ebitda: float | None = None
    net_income: float | None = None
    debt: float | None = None
    cash: float | None = None
    other_claims: float = 0.0
    interest: float | None = None
    years: list[Year] = field(default_factory=list)   # oldest first
    low_52w: float | None = None
    high_52w: float | None = None
    target_low: float | None = None
    target_mean: float | None = None
    target_high: float | None = None
    analysts: int | None = None
    notes: list[str] = field(default_factory=list)
    is_demo: bool = False


@dataclass
class Peer:
    ticker: str
    name: str
    market_cap: float | None = None
    enterprise_value: float | None = None
    ebitda: float | None = None
    net_income: float | None = None


def dcf_block_reason(company: Company) -> str | None:
    """Why a cash flow valuation would mislead for this kind of business."""
    industry = company.industry.lower()
    if "bank" in industry:
        return ("Banks borrow and lend as their actual business, so debt and operating cash flow "
                "don't mean what they mean elsewhere. A cash flow valuation would mislead.")
    if "insurance" in industry and "broker" not in industry:
        return ("Insurers hold premiums they will later pay out, so their operating cash flow is not "
                "free cash. A cash flow valuation would mislead.")
    if "reit" in industry:
        return ("Property trusts are valued on their assets and rental income, and buying property swamps "
                "their capital spending. A cash flow valuation would mislead.")
    if "capital markets" in industry or "mortgage finance" in industry:
        return ("This firm's balance sheet is its business, so debt and operating cash flow don't mean "
                "what they mean elsewhere. A cash flow valuation would mislead.")
    return None


def is_lender(company: Company) -> bool:
    """EV/EBITDA has no meaning when borrowing is the business."""
    industry = company.industry.lower()
    return any(word in industry for word in ("bank", "insurance", "capital markets", "mortgage finance")) \
        and "broker" not in industry


# --------------------------------------------------------------------------
# Raw downloads (cached; exceptions are never cached)
# --------------------------------------------------------------------------
@st.cache_data(ttl=ACCOUNTS_TTL, show_spinner=False)
def search(query: str) -> list[dict]:
    """Listed shares matching a name or ticker, best first."""
    query = query.strip()
    if not query:
        return []
    try:
        quotes = yf.Search(query, max_results=10, news_count=0, lists_count=0).quotes
    except Exception as error:
        raise _translate(error) from error
    found = [{"ticker": q["symbol"], "name": q.get("longname") or q.get("shortname") or q["symbol"],
              "exchange": q.get("exchDisp") or q.get("exchange") or "", "code": q.get("exchange", "")}
             for q in quotes if q.get("quoteType") == "EQUITY" and q.get("symbol")]
    # An exact ticker typed by the user always wins; over-the-counter lines go last.
    found.sort(key=lambda m: (m["ticker"].upper() != query.upper(), m["code"] in _OTC_EXCHANGES))
    return found


@st.cache_data(ttl=PRICE_TTL, show_spinner=False)
def fetch_info(ticker: str) -> dict:
    try:
        info = yf.Ticker(ticker).info or {}
    except Exception as error:
        translated = _translate(error)
        if isinstance(translated, RateLimited) or "404" not in str(error):
            raise translated from error
        raise NotFound(f"No listed share found for “{ticker}”.") from error
    if not (info.get("currentPrice") or info.get("regularMarketPrice") or info.get("previousClose")):
        raise NotFound(f"No share price found for “{ticker}”.")
    return dict(info)


def _frame_to_dict(frame) -> dict[str, dict[str, float | None]]:
    """{period end 'YYYY-MM-DD': {field: value}}."""
    if frame is None or getattr(frame, "empty", True):
        return {}
    return {str(column)[:10]: {str(key): _number(value) for key, value in frame[column].items()}
            for column in frame.columns}


class _Incomplete(Exception):
    """Carries a partial download out of the cache, so it is used once and fetched again next time."""

    def __init__(self, tables):
        super().__init__("incomplete accounts")
        self.tables = tables


@st.cache_data(ttl=ACCOUNTS_TTL, show_spinner=False)
def _complete_statements(ticker: str) -> dict:
    stock = yf.Ticker(ticker)
    requests = {
        "income": lambda: stock.get_income_stmt(freq="yearly"),
        "cashflow": lambda: stock.get_cash_flow(freq="yearly"),
        "balance": lambda: stock.get_balance_sheet(freq="yearly"),
        "balance_q": lambda: stock.get_balance_sheet(freq="quarterly"),
    }
    out = {}
    for name, request in requests.items():
        try:
            out[name] = _frame_to_dict(request())
        except Exception as error:
            translated = _translate(error)
            if isinstance(translated, RateLimited):
                raise translated from error
            out[name] = {}
    if not any(out.values()):
        # yfinance hides most failures, so "nothing at all" usually means it was refused.
        raise DataError("Yahoo Finance didn't return any accounts. It may be limiting requests, "
                        "so wait a minute and try again.")
    if not all(out.values()):
        raise _Incomplete(out)
    return out


def fetch_statements(ticker: str) -> dict:
    try:
        return _complete_statements(ticker)
    except _Incomplete as partial:
        return partial.tables


@st.cache_data(ttl=PRICE_TTL, show_spinner=False)
def fx_rate(source: str, target: str) -> float:
    """How many units of `target` one unit of `source` buys."""
    if source == target:
        return 1.0
    for pair, invert in ((f"{source}{target}=X", False), (f"{target}{source}=X", True)):
        try:
            history = yf.Ticker(pair).history(period="5d")
            close = _number(history["Close"].dropna().iloc[-1])
        except Exception as error:
            if isinstance(_translate(error), RateLimited):
                raise _translate(error) from error
            continue
        if close and close > 0:
            return 1 / close if invert else close
    raise DataError(f"No exchange rate available from {source} to {target}.")


@st.cache_data(ttl=PRICE_TTL, show_spinner=False)
def _live_us_10y() -> float:
    close = _number(yf.Ticker("^TNX").history(period="5d")["Close"].dropna().iloc[-1])
    if close is None or not 0.5 < close < 20:
        raise ValueError("implausible yield")   # raising keeps it out of the cache
    return close / 100


def risk_free(currency: str) -> tuple[float, str]:
    """10-year government yield for the currency the accounts are in, with where it came from."""
    if currency == "USD":
        try:
            return _live_us_10y(), "US 10-year Treasury, latest from Yahoo Finance"
        except Exception:
            pass
    if currency == "HKD":
        return RISK_FREE[currency], "Estimate: the US 10-year yield (the Hong Kong dollar is pegged)"
    if currency in RISK_FREE:
        names = {"USD": "US", "GBP": "UK", "EUR": "German"}
        return RISK_FREE[currency], f"Approximate {names.get(currency, currency)} 10-year yield, late December 2026"
    return RISK_FREE["USD"], f"No built-in {currency} rate, so the US 10-year is used. Check it."


# --------------------------------------------------------------------------
# Turn raw downloads into a Company
# --------------------------------------------------------------------------
def _first(row: dict, *keys) -> float | None:
    for key in keys:
        value = row.get(key)
        if value is not None:
            return value
    return None


def share_count(info: dict, price: float) -> float | None:
    """Shares that match the quoted price (handles multiple share classes and depositary receipts)."""
    stated = _number(info.get("impliedSharesOutstanding")) or _number(info.get("sharesOutstanding"))
    market_cap = _number(info.get("marketCap"))
    from_cap = market_cap / price if market_cap and price else None
    # Some feeds give market value in pence; that would inflate the count a hundredfold.
    if stated and from_cap:
        ratio = from_cap / stated
        if 50 < ratio < 200:
            from_cap /= 100
        return from_cap if abs(from_cap / stated - 1) > 0.2 else stated
    return stated or from_cap


def build_years(statements: dict, rate: float) -> list[Year]:
    income, cashflow = statements.get("income", {}), statements.get("cashflow", {})
    years = []
    for period in sorted(set(income) | set(cashflow)):
        i, c = income.get(period, {}), cashflow.get(period, {})
        revenue = _first(i, "TotalRevenue", "OperatingRevenue")
        operating = _first(c, "OperatingCashFlow")
        capex = _first(c, "CapitalExpenditure", "CapitalExpenditureReported")
        if revenue is None and operating is None:
            continue
        pretax, tax = i.get("PretaxIncome"), i.get("TaxProvision")
        tax_rate = i.get("TaxRateForCalcs")
        if tax_rate is None:
            tax_rate = tax / pretax if tax is not None and pretax and pretax > 0 else 0.25
        interest = abs(_first(i, "InterestExpense", "InterestExpenseNonOperating") or 0.0)
        # Some international accounts show interest paid under financing, so it was never deducted.
        in_financing = bool(c.get("InterestPaidCFF")) and not c.get("InterestPaidCFO")
        years.append(Year(
            label=period[:4],
            revenue=None if revenue is None else revenue * rate,
            operating_cash_flow=None if operating is None else operating * rate,
            capex=None if capex is None else abs(capex) * rate,
            interest=interest * rate,
            tax_rate=min(max(tax_rate, 0.0), 0.40),
            share_based_pay=abs(c.get("StockBasedCompensation") or 0.0) * rate,
            interest_in_operating=not in_financing,
        ))
    # Yahoo often includes a stale fifth column that is mostly blank.
    return [y for y in years if y.revenue is not None][-5:]


def _latest(table: dict) -> dict:
    for period in sorted(table, reverse=True):
        row = table[period]
        if row.get("TotalDebt") is not None or row.get("CashAndCashEquivalents") is not None:
            return row
    return {}


def build_company(ticker: str, info: dict, statements: dict, rate: float) -> Company:
    """Pure assembly from downloaded dictionaries. `rate` converts report currency to price currency."""
    currency, divisor = major_currency(info.get("currency"))
    report = major_currency(info.get("financialCurrency") or info.get("currency"))[0]

    def quoted(*keys):  # a per-share figure as quoted, so pence become pounds
        value = _number(_first(info, *keys))
        return None if value is None or value <= 0 else value / divisor

    def accounts(value):
        value = _number(value)
        return None if value is None else value * rate

    price = quoted("currentPrice", "regularMarketPrice", "previousClose")
    company = Company(
        ticker=ticker,
        name=info.get("longName") or info.get("shortName") or ticker,
        exchange=info.get("fullExchangeName") or info.get("exchange") or "",
        sector=info.get("sector") or "",
        industry=info.get("industry") or "",
        industry_key=info.get("industryKey") or "",
        currency=currency, report_currency=report, fx_rate=rate,
        price=price,
        shares=share_count(info, price) if price else None,
        beta=_number(info.get("beta")),
        low_52w=quoted("fiftyTwoWeekLow"), high_52w=quoted("fiftyTwoWeekHigh"),
        target_low=quoted("targetLowPrice"), target_mean=quoted("targetMeanPrice"),
        target_high=quoted("targetHighPrice"),
        analysts=info.get("numberOfAnalystOpinions"),
    )
    company.market_cap = price * company.shares if price and company.shares else None
    for name in ("low_52w", "high_52w", "target_low", "target_mean", "target_high"):
        value = getattr(company, name)
        if value and price and not 0.05 < value / price < 20:
            setattr(company, name, None)
    company.years = build_years(statements, rate)
    latest_year = company.years[-1] if company.years else Year("")

    income = statements.get("income", {})
    last_income = income[max(income)] if income else {}
    balance = _latest(statements.get("balance_q", {})) or _latest(statements.get("balance", {}))

    def pick(info_key, fallback):
        value = accounts(info.get(info_key))
        return fallback if value is None else value

    # Trailing twelve months where Yahoo has them (the same fields used for peers), else last year end.
    company.revenue = pick("totalRevenue", latest_year.revenue)
    company.ebitda = pick("ebitda", accounts(_first(last_income, "EBITDA", "NormalizedEBITDA")))
    company.net_income = pick("netIncomeToCommon",
                              accounts(_first(last_income, "NetIncomeCommonStockholders", "NetIncome")))

    debt = accounts(balance.get("TotalDebt"))
    cash = accounts(_first(balance, "CashCashEquivalentsAndShortTermInvestments", "CashAndCashEquivalents"))
    company.debt = debt if debt is not None else accounts(info.get("totalDebt"))
    company.cash = cash if cash is not None else accounts(info.get("totalCash"))
    company.other_claims = sum(accounts(balance.get(k)) or 0.0 for k in ("MinorityInterest", "PreferredStock"))
    company.interest = latest_year.interest or None

    if currency != report:
        company.notes.append(f"Accounts are in {report} and shares trade in {currency}. "
                             f"Converted at 1 {report} = {rate:.4f} {currency}.")
    if divisor > 1:
        company.notes.append(f"Yahoo quotes this share in {info.get('currency')}; "
                             f"prices are shown in {currency} (divided by {divisor}).")
    return company


def load_company(ticker: str, manual_rate: float | None = None) -> Company:
    info = fetch_info(ticker)
    currency = major_currency(info.get("currency"))[0]
    report = major_currency(info.get("financialCurrency") or info.get("currency"))[0]
    rate = manual_rate or fx_rate(report, currency)
    return build_company(ticker, info, fetch_statements(ticker), rate)


# --------------------------------------------------------------------------
# Peers
# --------------------------------------------------------------------------
def _name_key(name: str) -> str:
    """'Shell plc' and 'Shell PLC ADR' are the same business."""
    words = re.sub(r"[^a-z0-9 ]", " ", name.lower()).split()
    noise = {"plc", "inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited", "sa",
             "ag", "nv", "se", "spa", "adr", "ads", "class", "a", "b", "c", "the", "holdings", "holding",
             "group", "ordinary", "shares", "ab", "asa", "oyj"}
    kept = [w for w in words if w not in noise]
    return " ".join(kept[:2]) or name.lower()


def _screen(industry: str, region: str) -> list[dict]:
    industry = industry.replace(" - ", "—")   # the screener spells sub-industries with a long dash
    query = yf.EquityQuery("and", [yf.EquityQuery("eq", ["industry", industry]),
                                   yf.EquityQuery("eq", ["region", region])])
    return yf.screen(query, size=60, sortField="intradaymarketcap", sortAsc=False).get("quotes", [])


def pick_peers(company_name: str, ticker: str, market_cap: float | None, home: list[dict],
               global_: list[dict], wanted: int = 8) -> list[str]:
    """Choose from screener results: home market first, closest in size, one listing per business."""
    seen = {_name_key(company_name)}

    def usable(quotes, region):
        rows = []
        for q in quotes:
            symbol = q.get("symbol", "")
            name = q.get("longName") or q.get("shortName") or symbol
            if not symbol or symbol == ticker or q.get("exchange") in _OTC_EXCHANGES:
                continue
            # London also lists hundreds of foreign shares; keep domestic lines.
            if region == "gb" and (not symbol.endswith(".L") or symbol.startswith("0")):
                continue
            if region == "us" and "." in symbol:
                continue
            rows.append((symbol, name, _number(q.get("marketCap"))))
        return rows

    def closest(rows):
        if not market_cap:
            return rows
        return sorted(rows, key=lambda r: abs(math.log(r[2] / market_cap)) if r[2] and r[2] > 0 else 99)

    chosen = []
    home_region = REGION_BY_SUFFIX.get(suffix_of(ticker), "us")
    for quotes, region, limit in ((home, home_region, wanted), (global_, "us", wanted)):
        for symbol, name, _ in closest(usable(quotes, region)):
            key = _name_key(name)
            if len(chosen) >= limit:
                break
            if key not in seen:
                seen.add(key)
                chosen.append(symbol)
        if len(chosen) >= 5:
            break
    return chosen


@st.cache_data(ttl=ACCOUNTS_TTL, show_spinner=False)
def suggest_peers(ticker: str, name: str, industry: str, industry_key: str,
                  market_cap: float | None) -> list[str]:
    if not industry:
        return []
    region = REGION_BY_SUFFIX.get(suffix_of(ticker), "us")
    home, global_, failed = [], [], None
    try:
        home = _screen(industry, region)
        if region != "us":
            global_ = _screen(industry, "us")
    except Exception as error:
        failed = _translate(error)
        if isinstance(failed, RateLimited):
            raise failed from error
    chosen = pick_peers(name, ticker, market_cap, home, global_)
    if len(chosen) < 3 and industry_key:
        try:
            table = yf.Industry(industry_key).top_companies
            extra = [s for s in table.index if s != ticker and _name_key(str(table.loc[s, "name"])) != _name_key(name)]
            chosen += [s for s in extra if s not in chosen][: 8 - len(chosen)]
        except Exception as error:
            failed = _translate(error)
    if not chosen and failed:
        raise failed
    return chosen


@st.cache_data(ttl=60 * 60, show_spinner=False)
def _peer_info(ticker: str) -> dict:
    keys = ("shortName", "longName", "currency", "financialCurrency", "currentPrice", "regularMarketPrice",
            "previousClose", "marketCap", "sharesOutstanding", "impliedSharesOutstanding", "totalDebt",
            "totalCash", "ebitda", "netIncomeToCommon")
    info = fetch_info(ticker)
    return {k: info.get(k) for k in keys}


def build_peer(ticker: str, info: dict, rate: float, target_rate: float) -> Peer:
    """`rate` converts the peer's accounts to its price currency; `target_rate` then to ours."""
    _, divisor = major_currency(info.get("currency"))
    price = _number(info.get("currentPrice") or info.get("regularMarketPrice") or info.get("previousClose"))
    price = price / divisor if price else None
    shares = share_count(info, price) if price else None
    cap = price * shares if price and shares else None

    def accounts(key):
        value = _number(info.get(key))
        return None if value is None else value * rate

    debt, cash, ebitda, income = (accounts(k) for k in ("totalDebt", "totalCash", "ebitda", "netIncomeToCommon"))
    ev = cap + debt - cash if None not in (cap, debt, cash) else None

    def ours(value):
        return None if value is None else value * target_rate

    return Peer(ticker, info.get("longName") or info.get("shortName") or ticker,
                ours(cap), ours(ev), ours(ebitda), ours(income))


def load_peer(ticker: str, target_currency: str) -> Peer:
    info = _peer_info(ticker)
    currency = major_currency(info.get("currency"))[0]
    report = major_currency(info.get("financialCurrency") or info.get("currency"))[0]
    return build_peer(ticker, info, fx_rate(report, currency), fx_rate(currency, target_currency))


# --------------------------------------------------------------------------
# The made-up company: works with no connection at all
# --------------------------------------------------------------------------
DEMO_TICKER = "DEMO"


def demo_company() -> Company:
    m = 1_000_000
    years = [Year(str(label), revenue * m, operating * m, capex * m, interest=0.0, share_based_pay=5 * m)
             for label, revenue, operating, capex in
             ((2022, 862, 126.2, 40), (2023, 906, 132.6, 42), (2024, 952, 139.2, 44), (2025, 1000, 146, 46))]
    return Company(
        ticker=DEMO_TICKER, name="Harbour & Finch (made-up company)", exchange="Not a real listing",
        sector="Industrials", industry="Made-up industry", currency="GBP", report_currency="GBP",
        price=5.50, shares=200 * m, beta=1.0, market_cap=1100 * m,
        revenue=1000 * m, ebitda=180 * m, net_income=80 * m, debt=380 * m, cash=80 * m,
        years=years, low_52w=4.60, high_52w=6.40, target_low=5.20, target_mean=6.30, target_high=7.40,
        analysts=6, is_demo=True,
        notes=["Every number for this company is invented, so the app can be tried without live data."],
    )


def demo_peers() -> list[Peer]:
    m = 1_000_000
    rows = (("Northgate Tools", 1500, 9.0, 13.5), ("Alder Components", 900, 7.8, 11.8),
            ("Kestrel Industrial", 2100, 10.2, 15.9), ("Marlow Systems", 700, 8.4, 12.6),
            ("Penrose Engineering", 1300, 9.6, 14.4))
    return [Peer(f"DEMO{n}", name, cap * m, cap * 1.25 * m, cap * 1.25 / ev_multiple * m, cap / pe * m)
            for n, (name, cap, ev_multiple, pe) in enumerate(rows, start=1)]
