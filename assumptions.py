"""Starting assumptions for a company, and anything the user has changed."""
from __future__ import annotations

from dataclasses import replace

import streamlit as st

import data
import engine

# --------------------------------------------------------------------------
# Figures: downloaded values, overridden by anything the user types
# --------------------------------------------------------------------------
FIGURES = {   # attribute: (label, shown in millions)
    "revenue": ("Revenue, last 12 months", True),
    "ebitda": ("EBITDA, last 12 months", True),
    "net_income": ("Net profit, last 12 months", True),
    "debt": ("Total debt", True),
    "cash": ("Cash and short-term investments", True),
    "other_claims": ("Minority interests and preferred shares", True),
    "book_equity": ("Shareholders' equity (book value)", True),
    "shares": ("Shares in issue", True),
    "price": ("Share price", False),
}


def figure_key(ticker: str, name: str) -> str:
    return f"{ticker}|fig|{name}"


def with_overrides(company: data.Company) -> data.Company:
    changes = {}
    for name, (_, millions) in FIGURES.items():
        key = figure_key(company.ticker, name)
        typed = st.session_state.get(key)
        if typed is not None and typed != st.session_state.get(f"{key}|seed"):
            changes[name] = typed * 1e6 if millions else typed
    out = replace(company, **changes)
    if out.price and out.shares:
        out.market_cap = out.price * out.shares
    return out


# --------------------------------------------------------------------------
# Default assumptions
# --------------------------------------------------------------------------
def yearly_cash_flows(company: data.Company, subtract_pay: bool) -> tuple[list[str], list[float], list[float]]:
    labels, flows, revenues = [], [], []
    for y in company.years:
        if y.revenue is None or y.operating_cash_flow is None or y.capex is None:
            continue
        labels.append(y.label)
        revenues.append(y.revenue)
        flows.append(engine.unlevered_fcf(y.operating_cash_flow, y.capex, y.interest, y.tax_rate,
                                          y.share_based_pay, subtract_pay, y.interest_in_operating, y.lease_paid,
                                          min(y.leases / y.debt, 0.9) if y.lease_paid and y.debt else 0.0))
    return labels, flows, revenues


def past_growth(company: data.Company) -> tuple[float | None, int]:
    revenues = [y.revenue for y in company.years if y.revenue][-4:]
    periods = len(revenues) - 1
    return (engine.cagr(revenues[0], revenues[-1], periods), periods) if periods > 0 else (None, 0)


def setting(ticker: str, name: str, default):
    value = st.session_state.get(f"{ticker}|{name}")
    return default if value is None else value


def discount_rate(company: data.Company) -> tuple[engine.Wacc, str, bool]:
    default_rate, source = data.risk_free(company.report_currency)
    rate = setting(company.ticker, "rf", round(default_rate * 100, 2)) / 100
    erp = setting(company.ticker, "erp", round(data.ERP * 100, 2)) / 100
    beta = setting(company.ticker, "beta", company.beta)
    tax = company.years[-1].tax_rate if company.years else 0.25
    cost_of_debt, estimated = engine.estimate_cost_of_debt(company.interest, company.debt, rate)
    wacc = engine.cost_of_capital(rate, erp, beta, company.market_cap or 0.0, data.debt_without_leases(company) or 0.0,
                                  cost_of_debt, tax)
    return wacc, source, estimated


def default_assumptions(company: data.Company, subtract_pay: bool) -> dict:
    """Slider starting points, in percent."""
    untouched = {"rf": round(data.risk_free(company.report_currency)[0] * 100, 2) if company.is_demo else None,
                 "erp": round(data.ERP * 100, 2), "beta": 1.0}
    if company.is_demo and all(setting("DEMO", k, v) == v for k, v in untouched.items()):
        margin = 9.5 if subtract_pay else 10.0
        return {"growth": 5.0, "margin": margin, "wacc": 9.0, "terminal": 2.0}
    _, flows, revenues = yearly_cash_flows(company, subtract_pay)
    average = engine.average_margin(flows, revenues)
    growth, _ = past_growth(company)
    wacc, _, _ = discount_rate(company)
    terminal = 1.0 if company.report_currency in ("JPY", "CHF") else 2.0
    return {
        "growth": round(engine.clamp((growth if growth is not None else 0.03) * 100, 0.0, 15.0) * 2) / 2,
        "margin": round(max(average or 0.0, 0.0) * 100, 1),
        "wacc": round(wacc.wacc * 100, 1),
        "terminal": terminal,
    }


SLIDERS = ("growth", "margin", "wacc", "terminal")


def slider_key(ticker: str, name: str) -> str:
    return f"{ticker}|s|{name}"


def reset_sliders(ticker: str, names=SLIDERS) -> None:
    for name in names:
        st.session_state.pop(slider_key(ticker, name), None)
