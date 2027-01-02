# DealLens

What is today's share price betting on?

Type a listed company. DealLens downloads its accounts, values it two ways (discounted cash flow
and comparable companies), and runs the DCF backwards to find the growth the current price assumes.

- Football field: DCF, EV/EBITDA, P/E, 52-week and analyst ranges against today's price
- Reverse DCF with the break-even level for every assumption
- Sensitivity ranking, and the share of value that arrives after year five
- Bear, base and bull cases with a weighted value
- Buyout (LBO): return, debt paydown, and the most a buyer could pay for 20% a year
- "Was the market right?": the growth an old share price assumed, against what happened
- Banks and insurers valued on return on equity against price to book
- Oil, gold, copper and silver producers: the commodity price the shares assume
- Compare two companies, a watchlist ranked by how much growth each price assumes, and links that save your view
- Today's stories on the company and its industry, larger news organisations first
- Picks the method that suits the company (cash flows, similar companies, return on equity or assets) and explains the choice
- "10,000 futures": a Monte Carlo simulation of the valuation, with the ranges shown
- Excel model with live formulas, and a one-page PDF
- Handles pence quoting, accounts in a different currency, US receipts, banks, insurers and REITs
- A made-up demo company that works with no connection

For education only. Not investment advice.

## Put it online

1. Create a GitHub account, then a new repository called `deallens`.
2. In the repository choose **Add file > Upload files** and drag in everything inside this folder.
   On a Mac, press **Cmd + Shift + .** in Finder first, or the hidden `.streamlit` folder
   (the colours and fonts) is left behind. The app warns you if that happens.
3. Go to [share.streamlit.io](https://share.streamlit.io), sign in with GitHub and click **Create app**.
4. Pick the repository, branch `main`, file `app.py`, then **Deploy**.
5. Check live data: open Tesco, Apple, Shell and HSBC, and compare the price and revenue with Yahoo Finance.

## Run it on your Mac

```bash
cd deallens
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
streamlit run app.py
pytest
```

Needs Python 3.10 or newer.

## Files

| File | What it holds |
|---|---|
| `app.py` | What appears on screen and in what order |
| `ui.py`, `assets/` | The look and the animations: styles, valuation bars, rolling figures, front-page lens |
| `tools.py` | Scenarios, buyout, look-back test, commodity prices, banks, comparing, the watchlist and links |
| `assumptions.py`, `formats.py` | Starting assumptions and typed figures; how money and percentages are written |
| `method.py` | Picks the valuation method that suits each company, and says why |
| `study.py` | "Was the market right?": 128 companies, three years on. Figures in `assets/study.csv` |
| `simulate.py` | Monte Carlo: 10,000 versions of the valuation |
| `insight.py` | Stories, and "Your view" (switched off for now) |
| `export.py` | The Excel model and the PDF |
| `static/` | The DM Sans font (SIL Open Font License, included) |
| `engine.py` | Finance formulas only, no data calls |
| `data.py` | Yahoo Finance download, caching, currencies, fallbacks, demo company |
| `charts.py` | Plotly charts for the detail views |
| `tests/` | Formula, data-handling, download and whole-app tests (with a stand-in for Yahoo). The Excel test recalculates every formula in LibreOffice and compares it with the app |

## Check the maths

Open **Made-up demo**, then **More options** and set the years of fading growth to 0. It reproduces
the textbook five-year case: enterprise value £1,656m, £6.78 a share, 73% of value after year five,
and about 1.1% implied growth at £5.50.

## Default rates (29 December 2026)

| Input | Value |
|---|---|
| 10-year yields | US 5.05% (live when available), UK 5.05%, Germany 3.27% |
| Equity risk premium | 4.62%, Damodaran implied, 1 December 2026 |

The yields are approximate. `data.py` also holds late-2026 figures for JPY, CHF, CAD, AUD, INR and SEK; HKD uses the US yield (an estimate).

Update `RISK_FREE` and `ERP` at the top of `data.py`. All can also be changed inside the app.

## Known limits

- Yahoo Finance is unofficial and free. It can rate-limit shared servers, and its figures can be wrong or late.
- Interest *income* is not removed from operating cash flow, and long-term investments are not counted as cash.
  Both matter for cash-rich companies.
- Lease accounting differs between IFRS and US GAAP, so debt and EBITDA are not perfectly like for like,
  especially for US retailers with large leases.
- Debt is taken at book value, converted at today's exchange rate.
- One growth rate and one margin for years 1 to 5. A real model would forecast each line.
- The look-back test covers about three years, because Yahoo gives four years of accounts. It uses today's discount rate.
- The link between a commodity price and cash flow, the buyout's interest rate and fees, and the starting bear and
  bull cases are estimates. All but the 2% fee can be changed in the app.
- The watchlist lives in the page's web address, so bookmark the page to keep it.
