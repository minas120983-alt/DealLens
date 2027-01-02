"""Everything that touches Yahoo Finance: search, download, caching, currencies and fallbacks."""
from __future__ import annotations

import datetime
import math
import re
import time
from dataclasses import dataclass, field

import streamlit as st
import yfinance as yf
from curl_cffi import requests as http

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
    end: str = ""                        # period end, YYYY-MM-DD
    debt: float | None = None
    cash: float | None = None
    shares_ratio: float | None = None    # shares then / shares now
    leases: float = 0.0                  # rent still owed, part of debt
    lease_paid: float = 0.0              # rent left out of operating cash flow (international accounts)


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
    beta_source: str = "Yahoo"
    market_cap: float | None = None
    revenue: float | None = None         # latest twelve months
    ebitda: float | None = None
    net_income: float | None = None
    debt: float | None = None
    cash: float | None = None
    other_claims: float = 0.0
    book_equity: float | None = None     # belonging to ordinary shareholders
    interest: float | None = None
    leases: float = 0.0                  # rent still owed, part of debt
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
    revenue: float | None = None
    book_equity: float | None = None


# The share index each listing is measured against. A UK share compared with US shares looks safer than it is.
HOME_INDEX = {"L": ("^FTAS", "UK"), "DE": ("^GDAXI", "German"), "F": ("^GDAXI", "German"), "PA": ("^FCHI", "French"),
              "AS": ("^AEX", "Dutch"), "MI": ("FTSEMIB.MI", "Italian"), "MC": ("^IBEX", "Spanish"), "SW": ("^SSMI", "Swiss"),
              "ST": ("^OMX", "Swedish"), "TO": ("^GSPTSE", "Canadian"), "AX": ("^AXJO", "Australian"),
              "HK": ("^HSI", "Hong Kong"), "NS": ("^NSEI", "Indian"), "BO": ("^BSESN", "Indian"), "T": ("^N225", "Japanese"),
              "HE": ("^OMXH25", "Finnish"), "BR": ("^BFX", "Belgian"), "SI": ("^STI", "Singapore")}


def follows_ifrs(ticker: str) -> bool:
    """International accounts leave most rent out of operating cash flow. US and Japanese ones mostly don't."""
    return suffix_of(ticker) in REGION_BY_SUFFIX and suffix_of(ticker) not in ("", "T")


def debt_without_leases(company: Company) -> float | None:
    """For cash flow valuations: rent is already taken out of the cash flow, so it must not count as debt too."""
    return None if company.debt is None else company.debt - min(max(company.leases, 0.0), 0.9 * max(company.debt, 0.0))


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
# Second route to Yahoo
#
# yfinance needs a session token ("crumb") for company details, and Yahoo often refuses one to
# shared cloud servers. Prices, accounts and search have public addresses that need no token.
# --------------------------------------------------------------------------
_REFUSED_FOR = 15 * 60
_refused_at = 0.0      # when Yahoo last refused a token; while recent, go straight to the second route


def _token_refused() -> bool:
    return time.time() - _refused_at < _REFUSED_FOR


def _remember_refusal() -> None:
    global _refused_at
    _refused_at = time.time()


def _yahoo_json(path: str, **params) -> dict:
    """Read one of Yahoo's public addresses directly."""
    problem = "no reply"
    for host in ("query2", "query1"):
        try:
            reply = http.get(f"https://{host}.finance.yahoo.com{path}", params=params,
                             impersonate="chrome", timeout=15)
        except Exception as error:
            problem = type(error).__name__
            continue
        if reply.status_code == 200:
            return reply.json()
        if reply.status_code == 404:
            raise NotFound("Yahoo Finance has no such listing.")
        problem = f"error {reply.status_code}"
    if problem == "error 429":
        raise RateLimited("Yahoo Finance is limiting requests from this server. Wait a minute and try again.")
    raise DataError(f"Yahoo Finance refused the request ({problem}). Wait a minute and try again.")


def _chart(symbol: str, span: str = "5d", interval: str = "1d",
           with_dividends: bool = True) -> tuple[dict, dict[str, float]]:
    """(facts about the listing, {month 'YYYY-MM': closing price})."""
    result = _yahoo_json(f"/v8/finance/chart/{symbol}", range=span, interval=interval)["chart"]["result"][0]
    bars = result.get("indicators", {})
    plain = (bars.get("quote") or [{}])[0].get("close") or []
    closes = ((bars.get("adjclose") or [{}])[0].get("adjclose") or plain) if with_dividends else plain
    by_month = {}
    for stamp, close in zip(result.get("timestamp") or [], closes):
        if close:
            day = datetime.datetime.fromtimestamp(stamp + 43200, datetime.timezone.utc)
            by_month[day.strftime("%Y-%m")] = close
    return result["meta"], by_month


_INCOME = ("TotalRevenue", "OperatingRevenue", "PretaxIncome", "TaxProvision", "TaxRateForCalcs", "InterestExpense",
           "InterestExpenseNonOperating", "EBITDA", "NormalizedEBITDA", "EBIT", "ReconciledDepreciation", "NetIncomeCommonStockholders", "NetIncome")
_CASHFLOW = ("OperatingCashFlow", "CapitalExpenditure", "CapitalExpenditureReported", "StockBasedCompensation",
             "InterestPaidCFF", "InterestPaidCFO")
_BALANCE = ("TotalDebt", "CashAndCashEquivalents", "CashCashEquivalentsAndShortTermInvestments",
            "MinorityInterest", "PreferredStock", "OrdinarySharesNumber", "CommonStockEquity", "StockholdersEquity",
            "CapitalLeaseObligations", "CurrentCapitalLeaseObligation")
_TRAILING = ("TotalRevenue", "OperatingRevenue", "EBITDA", "NormalizedEBITDA", "EBIT", "ReconciledDepreciation",
             "NetIncomeCommonStockholders")
# Yahoo now leaves some rows blank under their old names and fills these codes instead.
_CODES = {"EQ2CG_12M": "annualTotalRevenue", "EQ2CG_TTM": "trailingTotalRevenue",
          "EQAFC_12M": "annualDilutedAverageShares"}


@st.cache_data(ttl=PRICE_TTL, show_spinner=False)
def _public_accounts(ticker: str) -> dict[str, list[tuple[str, float, str]]]:
    """{'annualTotalRevenue': [(period end, value, currency), ...oldest first]}."""
    types = ([f"annual{n}" for n in _INCOME + _CASHFLOW + _BALANCE] + [f"quarterly{n}" for n in _BALANCE]
             + [f"trailing{n}" for n in _TRAILING] + list(_CODES))
    reply = _yahoo_json(f"/ws/fundamentals-timeseries/v1/finance/timeseries/{ticker}", symbol=ticker,
                        type=",".join(types), period1=1483142400, period2=int(time.time()))
    out = {}
    for block in (reply.get("timeseries") or {}).get("result") or []:
        for name in block.get("meta", {}).get("type", []):
            rows = [(r["asOfDate"], _number((r.get("reportedValue") or r.get("restatedValue") or {}).get("raw")), r.get("currencyCode") or "")
                    for r in block.get(name) or [] if r]
            rows = sorted(r for r in rows if r[1] is not None)
            if rows:
                out.setdefault(_CODES.get(name, name), rows)
    # EBITDA is EBIT plus depreciation, so rebuild it where Yahoo leaves it blank.
    for prefix in ("annual", "trailing"):
        if f"{prefix}EBITDA" not in out:
            depreciation = {r[0]: r[1] for r in out.get(f"{prefix}ReconciledDepreciation", [])}
            rows = [(day, ebit + depreciation[day], code) for day, ebit, code in out.get(f"{prefix}EBIT", [])
                    if day in depreciation]
            if rows:
                out[f"{prefix}EBITDA"] = rows
    return out


def _listed_shares(accounts: dict) -> float | None:
    """Shares in the units being traded.

    A US receipt can stand for several ordinary shares (one TSM is five), and one Berkshire A is
    1,500 B. Yahoo's average share count is in traded units and its balance sheet count is not,
    so their ratio, rounded to a whole number, converts one to the other.
    """
    counts = accounts.get("quarterlyOrdinarySharesNumber", []) + accounts.get("annualOrdinarySharesNumber", [])
    if not counts:
        average = accounts.get("annualDilutedAverageShares")
        return average[-1][1] if average else None
    latest = max(counts, key=lambda r: r[0])[1]
    year_end = {r[0]: r[1] for r in accounts.get("annualOrdinarySharesNumber", [])}
    for day, average, _ in reversed(accounts.get("annualDilutedAverageShares", [])):
        if average > 0 and year_end.get(day):
            ratio = average / year_end[day]
            return latest * round(ratio) if ratio >= 1 else latest / round(1 / ratio)
    return latest


def _public_statements(ticker: str) -> dict:
    """The same tables fetch_statements gives, from the public address."""
    accounts = _public_accounts(ticker)

    def table(prefix, names):
        out: dict[str, dict] = {}
        for name in names:
            for period, value, _ in accounts.get(prefix + name, []):
                out.setdefault(period, {})[name] = value
        return out

    return {"income": table("annual", _INCOME), "cashflow": table("annual", _CASHFLOW),
            "balance": table("annual", _BALANCE), "balance_q": table("quarterly", _BALANCE)}


@st.cache_data(ttl=ACCOUNTS_TTL, show_spinner=False)
def _index_months(symbol: str) -> dict[str, float]:
    return _chart(symbol, "5y", "1mo")[1]


def _measured_beta(ticker: str) -> float | None:
    """Five years of monthly moves against the share's home market."""
    try:
        own, market = _chart(ticker, "5y", "1mo")[1], _index_months(HOME_INDEX.get(suffix_of(ticker), ("^GSPC", ""))[0])
    except Exception:
        return None
    months = sorted(set(own) & set(market))
    if len(months) < 36:
        return None
    pairs = [(own[b] / own[a] - 1, market[b] / market[a] - 1) for a, b in zip(months, months[1:])]
    mean_own, mean_market = (sum(p[i] for p in pairs) / len(pairs) for i in (0, 1))
    spread = sum((m - mean_market) ** 2 for _, m in pairs)
    return sum((o - mean_own) * (m - mean_market) for o, m in pairs) / spread if spread else None


@st.cache_data(ttl=ACCOUNTS_TTL, show_spinner=False)
def _beta(ticker: str) -> float | None:
    return _measured_beta(ticker)


def _public_info(ticker: str) -> dict:
    """The parts of yfinance's `info` this app uses, from addresses that need no token."""
    try:
        meta, _ = _chart(ticker)
    except NotFound as error:
        raise NotFound(f"No listed share found for “{ticker}”.") from error
    if not meta.get("regularMarketPrice"):
        raise NotFound(f"No share price found for “{ticker}”.")
    currency = meta.get("currency")
    info = {"currentPrice": meta["regularMarketPrice"], "currency": currency,
            "longName": meta.get("longName"), "shortName": meta.get("shortName"),
            "fullExchangeName": meta.get("fullExchangeName"),
            "fiftyTwoWeekLow": meta.get("fiftyTwoWeekLow"), "fiftyTwoWeekHigh": meta.get("fiftyTwoWeekHigh")}
    try:
        for quote in _yahoo_json("/v1/finance/search", q=ticker, quotesCount=5, newsCount=0).get("quotes", []):
            if quote.get("symbol", "").upper() == ticker.upper():
                industry = quote.get("industryDisp") or quote.get("industry") or ""
                info.update(sector=quote.get("sectorDisp") or quote.get("sector"), industry=industry,
                            industryKey=re.sub(r"[^a-z0-9]+", "-", industry.lower()).strip("-"))
    except DataError:
        pass
    try:
        accounts = _public_accounts(ticker)
    except DataError:
        accounts = {}

    def latest(*names):
        rows = [accounts[n][-1] for n in names if accounts.get(n)]
        return max(rows, key=lambda r: r[0]) if rows else (None, None, None)

    # The newer of the trailing twelve months and the last full year.
    for key, name in (("totalRevenue", "TotalRevenue"), ("ebitda", "EBITDA"),
                      ("netIncomeToCommon", "NetIncomeCommonStockholders")):
        info[key] = latest(f"trailing{name}", f"annual{name}")[1]
    if info["totalRevenue"] is None:
        info["totalRevenue"] = latest("trailingOperatingRevenue", "annualOperatingRevenue")[1]
    if info["ebitda"] is None:
        info["ebitda"] = latest("trailingNormalizedEBITDA", "annualNormalizedEBITDA")[1]
    info["financialCurrency"] = latest("annualTotalRevenue", "quarterlyTotalDebt", "annualTotalDebt",
                                       "annualNetIncomeCommonStockholders")[2] or currency
    info["totalDebt"] = latest("quarterlyTotalDebt", "annualTotalDebt")[1]
    info["bookEquity"] = latest("quarterlyCommonStockEquity", "annualCommonStockEquity")[1]
    cash = "CashCashEquivalentsAndShortTermInvestments"
    info["totalCash"] = (latest(f"quarterly{cash}", f"annual{cash}")[1]
                         or latest("quarterlyCashAndCashEquivalents", "annualCashAndCashEquivalents")[1])
    info["sharesOutstanding"] = _listed_shares(accounts)
    return info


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
        if _token_refused():
            raise ConnectionError("token refused")
        quotes = yf.Search(query, max_results=10, news_count=0, lists_count=0).quotes
    except Exception:
        quotes = _yahoo_json("/v1/finance/search", q=query, quotesCount=10, newsCount=0).get("quotes", [])
    found = [{"ticker": q["symbol"], "name": q.get("longname") or q.get("shortname") or q["symbol"],
              "exchange": q.get("exchDisp") or q.get("exchange") or "", "code": q.get("exchange", "")}
             for q in quotes if q.get("quoteType") == "EQUITY" and q.get("symbol")]
    # An exact ticker typed by the user always wins; over-the-counter lines go last.
    found.sort(key=lambda m: (m["ticker"].upper() != query.upper(), m["code"] in _OTC_EXCHANGES))
    return found


@st.cache_data(ttl=PRICE_TTL, show_spinner=False)
def fetch_info(ticker: str) -> dict:
    info = {}
    if not _token_refused():
        try:
            info = yf.Ticker(ticker).info or {}
        except Exception:
            info = {}
        if info.get("currentPrice") or info.get("regularMarketPrice") or info.get("previousClose"):
            return dict(info)
    # yfinance hides refusals and returns an empty record, so an empty one proves nothing: ask the other way.
    found = _public_info(ticker)
    _remember_refusal()
    return {**info, **found}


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
    if _token_refused():
        tables = _public_statements(ticker)
        if not any(tables.values()):
            raise DataError("Yahoo Finance has no accounts for this listing.")
        return tables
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


def _last_close(symbol: str) -> float | None:
    if not _token_refused():
        try:
            return _number(yf.Ticker(symbol).history(period="5d")["Close"].dropna().iloc[-1])
        except Exception:
            pass
    return _number(_chart(symbol)[0].get("regularMarketPrice"))


@st.cache_data(ttl=PRICE_TTL, show_spinner=False)
def fx_rate(source: str, target: str) -> float:
    """How many units of `target` one unit of `source` buys."""
    if source == target:
        return 1.0
    for pair, invert in ((f"{source}{target}=X", False), (f"{target}{source}=X", True)):
        try:
            close = _last_close(pair)
        except Exception as error:
            if isinstance(_translate(error), RateLimited):
                raise _translate(error) from error
            continue
        if close and close > 0:
            return 1 / close if invert else close
    raise DataError(f"No exchange rate available from {source} to {target}.")


@st.cache_data(ttl=PRICE_TTL, show_spinner=False)
def _live_us_10y() -> float:
    close = _last_close("^TNX")
    if close is None or not 0.5 < close < 20:
        raise ValueError("implausible yield")   # raising keeps it out of the cache
    return close / 100


# --------------------------------------------------------------------------
# Stories
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Story:
    title: str
    publisher: str
    link: str
    published: int      # seconds since 1970

    @property
    def day(self) -> str:
        return f"{datetime.datetime.fromtimestamp(self.published, datetime.timezone.utc):%d %B %Y}".lstrip("0")


# Extra search words for an industry, beside its companies' names. Yahoo matches few general topics,
# so only words that were seen to return recent stories are here.
_TOPICS = {
    "grocery-stores": "grocery", "software-infrastructure": "software", "software-application": "software",
    "semiconductors": "semiconductors", "oil-gas-integrated": "crude oil", "oil-gas-e-p": "crude oil",
    "drug-manufacturers-general": "pharma", "banks-diversified": "banks", "banks-regional": "banks",
    "telecom-services": "telecom", "auto-manufacturers": "auto", "aerospace-defense": "defense", "airlines": "airlines",
    "other-industrial-metals-mining": "mining", "copper": "copper", "gold": "gold", "luxury-goods": "luxury",
    "restaurants": "restaurant", "insurance-life": "insurance", "tobacco": "tobacco",
}
_MAJOR = ("reuters", "bloomberg", "financial times", "wall street journal", "associated press", "ap finance", "cnbc",
          "bbc", "guardian", "telegraph", "economist", "barrons", "barron's", "fortune", "sky news", "the times",
          "new york times", "marketwatch", "yahoo finance", "city am", "euronews", "business insider")
# Mostly automated or stock-tip pieces, so they go last.
_TIPS = ("motley fool", "zacks", "simply wall st", "insider monkey", "tikr", "24/7 wall st", "gurufocus", "benzinga",
         "stockstory", "investor's business daily", "trefis", "barchart",
         "pr newswire", "business wire", "globenewswire", "accesswire", "newsfile")     # company press releases
STORY_DAYS = 21


def _search_name(name: str) -> str:
    """'J Sainsbury plc' -> 'J Sainsbury': the search finds more without the legal ending."""
    short = re.sub(r"([\s,]+(public limited|public|group|plc|p\.l\.c|inc|incorporated|corp|corporation|company|co|ltd|limited|n\.?v|s\.?a|ag|se|spa)\.?)+$",
                   "", name.strip(), flags=re.I)
    return re.sub(r"^the\s+", "", short, flags=re.I) or name


def rank_stories(raw: list[dict], limit: int, skip: set[str] = frozenset()) -> list[Story]:
    """Recent stories, large news organisations first, each one once."""
    now, seen, kept = time.time(), set(skip), []
    for item in raw:
        title, link, when = item.get("title"), str(item.get("link") or ""), _number(item.get("providerPublishTime"))
        if not title or title.startswith("BC-") or not link.startswith("https://") or not when or not 0 <= now - when + 3600 <= STORY_DAYS * 86400:
            continue
        key = re.sub(r"\W+", "", title.lower())[:60]
        if key in seen:
            continue
        seen.add(key)
        publisher = str(item.get("publisher") or "Unknown")
        low = publisher.lower()
        # Being a large organisation is worth a week of freshness.
        score = (now - when) / 86400 - 7 * any(m in low for m in _MAJOR) + 10 * any(t in low for t in _TIPS)
        kept.append((score, Story(str(title), publisher, link, int(when))))
    return [story for _, story in sorted(kept, key=lambda pair: pair[0])[:limit]]


@st.cache_data(ttl=PRICE_TTL, show_spinner=False)
def _news(query: str) -> list[dict]:
    return _yahoo_json("/v1/finance/search", q=query, quotesCount=0, newsCount=25).get("news") or []


@st.cache_data(ttl=PRICE_TTL, show_spinner=False)
def stories(name: str, industry_key: str, rivals: tuple[str, ...]) -> tuple[list[Story], list[Story], bool]:
    """(about the company, about its industry, whether anything failed)."""
    failed = False

    def fetch(query):
        nonlocal failed
        try:
            return _news(query)
        except Exception:
            failed = True
            return []

    own = rank_stories(fetch(_search_name(name)), 5)
    skip = {re.sub(r"\W+", "", s.title.lower())[:60] for s in own}
    searches = ([_TOPICS[industry_key]] if industry_key in _TOPICS else []) + [_search_name(r) for r in rivals]
    # Two from each search at most, best ones first, so one busy company can't fill the list.
    industry = []
    ranked = [rank_stories(fetch(query), 2, skip) for query in searches]
    for place in (0, 1):
        for found in ranked:
            if len(found) > place and found[place].title not in {s.title for s in industry}:
                industry.append(found[place])
    return own, industry[:6], failed


# --------------------------------------------------------------------------
# Past prices and commodities
# --------------------------------------------------------------------------
@st.cache_data(ttl=ACCOUNTS_TTL, show_spinner=False)
def monthly_prices(symbol: str) -> dict[str, float]:
    """{month 'YYYY-MM': price at the end of it} for five years, in the main currency unit."""
    if symbol == DEMO_TICKER:
        return dict(DEMO_PRICES)
    meta, prices = _chart(symbol, "5y", "1mo", with_dividends=False)
    divisor = major_currency(meta.get("currency"))[1]
    return {month: price / divisor for month, price in prices.items()}


def months_after(day: str, months: int) -> str:
    """'2025-02-28', 3 -> '2025-05'."""
    number = int(day[:4]) * 12 + int(day[5:7]) - 1 + months
    return f"{number // 12}-{number % 12 + 1:02d}"


@dataclass(frozen=True)
class Commodity:
    name: str
    symbol: str
    unit: str
    elasticity: float     # % change in cash flow for a 1% change in price. An estimate, not data.


_OIL, _GOLD = ("Brent oil", "BZ=F", "a barrel"), ("Gold", "GC=F", "an ounce")
_COMMODITIES = {
    "oil & gas integrated": Commodity(*_OIL, 1.2),
    "oil & gas e&p": Commodity(*_OIL, 2.0),
    "gold": Commodity(*_GOLD, 2.0),
    "copper": Commodity("Copper", "HG=F", "a pound", 2.0),
    "silver": Commodity("Silver", "SI=F", "an ounce", 2.0),
}


def commodity_for(company: Company) -> Commodity | None:
    return _COMMODITIES.get(company.industry.lower())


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


def _leases(row: dict) -> float:
    return max(row.get("CapitalLeaseObligations") or 0.0, 0.0)


def build_years(statements: dict, rate: float, ifrs: bool = False) -> list[Year]:
    income, cashflow = statements.get("income", {}), statements.get("cashflow", {})
    balance = statements.get("balance", {})
    counts = {p: row["OrdinarySharesNumber"] for table in (balance, statements.get("balance_q", {}))
              for p, row in table.items() if row.get("OrdinarySharesNumber")}
    latest_count = counts[max(counts)] if counts else None

    def converted(value):
        return None if value is None else value * rate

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
            end=period,
            debt=converted(balance.get(period, {}).get("TotalDebt")),
            cash=converted(_first(balance.get(period, {}), "CashCashEquivalentsAndShortTermInvestments",
                                  "CashAndCashEquivalents")),
            shares_ratio=counts[period] / latest_count if period in counts else None,
            leases=_leases(balance.get(period, {})) * rate,
            # Rent due within a year stands in for rent paid, which Yahoo doesn't separate.
            lease_paid=max(balance.get(period, {}).get("CurrentCapitalLeaseObligation") or 0.0, 0.0) * rate if ifrs else 0.0,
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
        beta_source=info.get("betaSource") or "Yahoo",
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
    if not company.industry:
        company.notes.append("Yahoo didn't give an industry. If this is a bank, insurer or property trust, "
                             "ignore the cash flow value.")
    company.years = build_years(statements, rate, follows_ifrs(ticker))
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
    company.book_equity = accounts(_first(balance, "CommonStockEquity", "StockholdersEquity"))
    company.interest = latest_year.interest or None
    company.leases = _leases(balance) * rate or latest_year.leases

    if currency != report:
        company.notes.append(f"Accounts are in {report} and shares trade in {currency}. "
                             f"Converted at 1 {report} = {rate:.4f} {currency}.")
    if divisor > 1:
        company.notes.append(f"Yahoo quotes this share in {info.get('currency')}; "
                             f"prices are shown in {currency} (divided by {divisor}).")
    return company


def load_company(ticker: str, manual_rate: float | None = None) -> Company:
    info = fetch_info(ticker)
    home = HOME_INDEX.get(suffix_of(ticker))
    if info.get("beta") is None or home:      # Yahoo compares every share with the US market
        beta = _beta(ticker)
        if beta is not None:
            against = f"the {home[1]} market" if home else "the US market"
            info = {**info, "beta": beta, "betaSource": f"Against {against}, 5 years of monthly prices"}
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


# Used when Yahoo's screener is unavailable. Yahoo industry -> well-known listings, home market first in use.
_BUILT_IN_PEERS = {
    "grocery-stores": "TSCO.L SBRY.L MKS.L OCDO.L KR ACI AD.AS CA.PA",
    "discount-stores": "WMT COST TGT DG DLTR BME.L",
    "consumer-electronics": "AAPL SONY 6752.T 005930.KS SONO GPRO",
    "software-infrastructure": "MSFT ORCL ADBE PANW CRWD SNPS",
    "software-application": "CRM SAP INTU NOW ADSK SGE.L",
    "semiconductors": "NVDA AVGO AMD INTC QCOM TXN",
    "internet-content-information": "GOOGL META PINS RDDT AUTO.L RMV.L",
    "internet-retail": "AMZN EBAY MELI NXT.L ZAL.DE",
    "oil-gas-integrated": "SHEL.L BP.L TTE.PA XOM CVX EQNR.OL ENI.MI",
    "drug-manufacturers-general": "AZN.L GSK.L PFE MRK NVS SAN.PA ABBV",
    "banks-diversified": "HSBA.L BARC.L STAN.L JPM BAC C WFC",
    "banks-regional": "LLOY.L NWG.L USB PNC TFC",
    "telecom-services": "VOD.L BT-A.L VZ T DTE.DE ORA.PA TEF.MC",
    "beverages-non-alcoholic": "KO PEP KDP CCEP MNST",
    "beverages-wineries-distilleries": "DGE.L RI.PA BF-B STZ CPR.MI",
    "beverages-brewers": "ABI.BR HEIA.AS TAP CARL-B.CO",
    "household-personal-products": "ULVR.L RKT.L PG CL KMB HEN3.DE",
    "packaged-foods": "NESN.SW GIS MDLZ KHC BN.PA ABF.L",
    "restaurants": "MCD SBUX YUM CMG CPG.L",
    "auto-manufacturers": "TSLA F GM VOW3.DE BMW.DE TM STLA",
    "aerospace-defense": "BA.L RR.L LMT RTX GD NOC AIR.PA",
    "airlines": "IAG.L EZJ.L RYAAY DAL UAL LHA.DE",
    "other-industrial-metals-mining": "RIO.L BHP AAL.L GLEN.L VALE",
    "copper": "FCX ANTO.L SCCO",
    "utilities-regulated-electric": "NG.L SSE.L DUK SO NEE IBE.MC",
    "luxury-goods": "MC.PA RMS.PA CFR.SW BRBY.L KER.PA",
    "footwear-accessories": "NKE ADS.DE PUM.DE DECK JD.L",
    "entertainment": "DIS NFLX LYV UMG.AS",
    "specialty-industrial-machinery": "SIE.DE SMIN.L IMI.L SPX.L EMR ITW",
    "home-improvement-retail": "KGF.L HD LOW",
    "tobacco": "BATS.L IMB.L PM MO",
    "credit-services": "V MA PYPL AXP",
    "specialty-business-services": "REL.L RTO.L CTAS",
    "residential-construction": "BTRW.L PSN.L TW.L BKG.L DHI LEN",
    "insurance-life": "PRU.L LGEN.L AV.L MET PRU",
    "reit-diversified": "LAND.L BLND.L LMP.L WPC BNL",
    "reit-industrial": "SGRO.L BBOX.L PLD STAG FR",
    "reit-retail": "SUPR.L HMSO.L O SPG REG KIM",
    "reit-office": "DLN.L GPE.L BXP VNO KRC",
    "reit-residential": "GRI.L UTG.L MAA ESS UDR CPT",
    "reit-healthcare-facilities": "WELL VTR OHI DOC",
    "insurance-diversified": "AV.L ALV.DE CS.PA ZURN.SW AIG G.MI",
    "insurance-property-casualty": "ADM.L HSX.L LRE.L TRV CB ALL",
    "asset-management": "ABDN.L MNG.L BLK TROW BEN",
    "capital-markets": "GS MS SCHW IBKR",
    "utilities-diversified": "CNA.L SSE.L ENGI.PA SRE ENEL.MI",
    "utilities-regulated-water": "SVT.L UU.L PNN.L AWK WTRG",
    "utilities-regulated-gas": "ATO NI SR NG.L",
    "oil-gas-e-p": "HBR.L COP EOG FANG DVN",
    "gold": "FRES.L EDV.L NEM AEM KGC",
    "steel": "NUE STLD MT.AS RS",
    "specialty-chemicals": "CRDA.L JMAT.L LIN ECL SHW",
    "farm-heavy-construction-machinery": "CAT DE PCAR VOLV-B.ST CMI",
    "medical-devices": "SN.L MDT ABT SYK BSX",
    "biotechnology": "AMGN GILD VRTX REGN BIIB",
    "healthcare-plans": "UNH ELV CI HUM",
    "travel-services": "BKNG EXPE ABNB CCL RCL",
    "lodging": "IHG.L WTB.L MAR HLT",
    "gambling": "ENT.L FLUT DKNG LTMC.MI",
    "information-technology-services": "ACN IBM CAP.PA CTSH",
    "railroads": "UNP CSX NSC CNR.TO",
    "integrated-freight-logistics": "UPS FDX DHL.DE",
    "apparel-retail": "FRAS.L TJX ROST ITX.MC HM-B.ST",
    "building-materials": "CRH VMC MLM HEI.DE",
    "financial-data-stock-exchanges": "LSEG.L EXPN.L SPGI MCO ICE",
    "engineering-construction": "BBY.L KIE.L DG.PA J",
    "communication-equipment": "CSCO NOK MSI ERIC-B.ST",
    "computer-hardware": "DELL HPQ HPE LOGI",
}


def built_in_peers(ticker: str, name: str, industry_key: str) -> list[str]:
    key = industry_key or ""
    found = _BUILT_IN_PEERS.get(key, "").split()
    if not found:      # the nearest relative: another kind of property trust, insurer or utility
        family = key.split("-")[0]
        found = next((names.split() for k, names in _BUILT_IN_PEERS.items()
                      if family in ("reit", "insurance", "utilities", "banks") and k.startswith(family + "-")), [])
    listed = [t for t in found if t != ticker]
    # The same business listed elsewhere (SHEL and SHEL.L) is not a comparable.
    stem = ticker.split(".")[0]
    listed = [t for t in listed if t.split(".")[0] != stem]
    return sorted(listed, key=lambda t: suffix_of(t) != suffix_of(ticker))[:7]


@st.cache_data(ttl=ACCOUNTS_TTL, show_spinner=False)
def suggest_peers(ticker: str, name: str, industry: str, industry_key: str,
                  market_cap: float | None) -> list[str]:
    if not industry:
        return []
    region = REGION_BY_SUFFIX.get(suffix_of(ticker), "us")
    home, global_, failed = [], [], None
    if _token_refused():      # Yahoo's screener needs the token too
        return built_in_peers(ticker, name, industry_key)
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
    if not chosen:
        chosen = built_in_peers(ticker, name, industry_key)
    if not chosen and failed:
        raise failed
    return chosen


@st.cache_data(ttl=60 * 60, show_spinner=False)
def _peer_info(ticker: str) -> dict:
    keys = ("shortName", "longName", "currency", "financialCurrency", "currentPrice", "regularMarketPrice",
            "previousClose", "marketCap", "sharesOutstanding", "impliedSharesOutstanding", "totalDebt",
            "totalCash", "ebitda", "netIncomeToCommon", "totalRevenue", "bookValue", "bookEquity")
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

    book = accounts("bookEquity")
    if book is None and shares and accounts("bookValue") is not None:
        book = accounts("bookValue") * shares

    def ours(value):
        return None if value is None else value * target_rate

    return Peer(ticker, info.get("longName") or info.get("shortName") or ticker,
                ours(cap), ours(ev), ours(ebitda), ours(income), ours(accounts("totalRevenue")), ours(book))


def load_peer(ticker: str, target_currency: str) -> Peer:
    info = _peer_info(ticker)
    currency = major_currency(info.get("currency"))[0]
    report = major_currency(info.get("financialCurrency") or info.get("currency"))[0]
    return build_peer(ticker, info, fx_rate(report, currency), fx_rate(currency, target_currency))


# --------------------------------------------------------------------------
# The made-up company: works with no connection at all
# --------------------------------------------------------------------------
DEMO_TICKER = "DEMO"
DEMO_PRICES = {"2023-03": 4.40, "2024-03": 4.95, "2025-03": 5.20, "2026-03": 5.35}


def demo_company() -> Company:
    m = 1_000_000
    years = [Year(str(label), revenue * m, operating * m, capex * m, interest=0.0, share_based_pay=5 * m,
                  end=f"{label}-12-31", debt=debt * m, cash=80 * m, shares_ratio=1.0)
             for label, revenue, operating, capex, debt in
             ((2022, 862, 126.2, 40, 440), (2023, 906, 132.6, 42, 420), (2024, 952, 139.2, 44, 400),
              (2025, 1000, 146, 46, 380))]
    return Company(
        ticker=DEMO_TICKER, name="Harbour & Finch (made-up company)", exchange="Not a real listing",
        sector="Industrials", industry="Made-up industry", currency="GBP", report_currency="GBP",
        price=5.50, shares=200 * m, beta=1.0, market_cap=1100 * m,
        revenue=1000 * m, ebitda=180 * m, net_income=80 * m, debt=380 * m, cash=80 * m, book_equity=620 * m,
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
