"""Finance formulas only: no data calls and no interface code, so every line can be tested.

Conventions: rates are decimals (0.05 means 5%), money is in one currency,
and cash flows arrive at the end of each year.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

BETA_FLOOR, BETA_CAP = 0.6, 2.0


def clamp(x: float, low: float, high: float) -> float:
    return max(low, min(high, x))


# --------------------------------------------------------------------------
# Discount rate
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Wacc:
    risk_free: float
    erp: float
    beta_raw: float | None
    beta: float
    cost_of_equity: float
    cost_of_debt: float
    tax_rate: float
    equity_weight: float
    debt_weight: float
    wacc: float


def estimate_cost_of_debt(interest: float | None, debt: float | None, risk_free: float) -> tuple[float, bool]:
    """Interest paid divided by debt, kept between the risk-free rate and 5 points above it.

    Returns (rate, is_estimate). With no usable figures it assumes risk-free + 1.5 points.
    """
    if interest and debt and interest > 0 and debt > 0:
        return clamp(interest / debt, risk_free, risk_free + 0.05), False
    return risk_free + 0.015, True


def cost_of_capital(risk_free: float, erp: float, beta: float | None, market_cap: float,
                    debt: float, cost_of_debt: float, tax_rate: float) -> Wacc:
    """CAPM for equity, then weight equity and after-tax debt by their size."""
    used_beta = clamp(1.0 if beta is None else beta, BETA_FLOOR, BETA_CAP)
    cost_of_equity = risk_free + used_beta * erp
    debt = max(debt, 0.0)
    total = market_cap + debt
    equity_weight = market_cap / total if total > 0 else 1.0
    debt_weight = 1.0 - equity_weight
    wacc = equity_weight * cost_of_equity + debt_weight * cost_of_debt * (1 - tax_rate)
    return Wacc(risk_free, erp, beta, used_beta, cost_of_equity, cost_of_debt, tax_rate,
                equity_weight, debt_weight, wacc)


# --------------------------------------------------------------------------
# Cash flow
# --------------------------------------------------------------------------
def unlevered_fcf(operating_cash_flow: float, capex: float, interest: float = 0.0, tax_rate: float = 0.25,
                  share_based_pay: float = 0.0, subtract_share_based_pay: bool = False,
                  interest_in_operating: bool = True, lease_paid: float = 0.0, lease_share: float = 0.0) -> float:
    """Cash available to lenders and shareholders together.

    capex may be passed with either sign. Interest is added back (after tax) only when
    the accounts deducted it inside operating cash flow. Rent is a running cost: `lease_paid` comes off, and
    `lease_share`, the part of interest that is really rent, is never added back.
    """
    fcf = operating_cash_flow - abs(capex) - abs(lease_paid)
    if interest_in_operating:
        fcf += abs(interest) * (1 - lease_share) * (1 - tax_rate)
    else:
        fcf -= abs(interest) * lease_share * (1 - tax_rate)
    if subtract_share_based_pay:
        fcf -= abs(share_based_pay)
    return fcf


def average_margin(cash_flows: list[float], revenues: list[float], max_years: int = 4) -> float | None:
    """Simple average of yearly cash flow / revenue. Lists are ordered oldest to newest."""
    pairs = [(f, r) for f, r in zip(cash_flows, revenues) if f is not None and r and r > 0][-max_years:]
    if not pairs:
        return None
    return sum(f / r for f, r in pairs) / len(pairs)


def cagr(first: float | None, last: float | None, periods: int) -> float | None:
    """Compound annual growth rate. Undefined when either end is zero or negative."""
    if first is None or last is None or first <= 0 or last <= 0 or periods <= 0:
        return None
    return (last / first) ** (1 / periods) - 1


# --------------------------------------------------------------------------
# Discounted cash flow
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Inputs:
    revenue: float
    margin: float            # free cash flow / revenue
    growth: float            # years 1 to 5
    wacc: float
    terminal_growth: float
    net_debt: float
    shares: float
    other_claims: float = 0.0   # minority interests and preferred shares
    years: int = 5
    fade_years: int = 5


@dataclass(frozen=True)
class Dcf:
    growth_path: list[float]
    cash_flows: list[float]
    present_values: list[float]
    terminal_value: float
    pv_terminal: float
    enterprise_value: float
    equity_value: float
    value_per_share: float
    pv_first_years: float
    pv_fade_years: float

    @property
    def share_after_first_years(self) -> float:
        """Portion of enterprise value that arrives after year five."""
        if self.enterprise_value <= 0:
            return 0.0
        return (self.pv_fade_years + self.pv_terminal) / self.enterprise_value

    @property
    def terminal_share(self) -> float:
        return self.pv_terminal / self.enterprise_value if self.enterprise_value > 0 else 0.0


def growth_path(growth: float, terminal_growth: float, years: int = 5, fade_years: int = 5) -> list[float]:
    """Flat growth for `years`, then equal steps down (or up) to the long-run rate."""
    fade = [growth + (terminal_growth - growth) * step / fade_years for step in range(1, fade_years + 1)]
    return [growth] * years + fade


def dcf(i: Inputs) -> Dcf:
    if i.terminal_growth >= i.wacc:
        raise ValueError("Long-run growth must be below the discount rate.")
    if i.shares <= 0:
        raise ValueError("Share count must be positive.")
    path = growth_path(i.growth, i.terminal_growth, i.years, i.fade_years)
    flow = i.revenue * i.margin
    flows, values = [], []
    for year, g in enumerate(path, start=1):
        flow *= 1 + g
        flows.append(flow)
        values.append(flow / (1 + i.wacc) ** year)
    terminal = flows[-1] * (1 + i.terminal_growth) / (i.wacc - i.terminal_growth)
    pv_terminal = terminal / (1 + i.wacc) ** len(path)
    enterprise = sum(values) + pv_terminal
    equity = enterprise - i.net_debt - i.other_claims
    return Dcf(path, flows, values, terminal, pv_terminal, enterprise, equity, equity / i.shares,
               sum(values[:i.years]), sum(values[i.years:]))


def value_per_share(i: Inputs) -> float:
    return dcf(i).value_per_share


# --------------------------------------------------------------------------
# Reverse DCF: what does the share price assume?
# --------------------------------------------------------------------------
def solve(func, target: float, low: float, high: float, tolerance: float = 1e-9) -> float | None:
    """Bisection for a function that only rises or only falls. None if the answer is outside the range."""
    f_low, f_high = func(low) - target, func(high) - target
    if f_low == 0:
        return low
    if f_high == 0:
        return high
    if (f_low > 0) == (f_high > 0):
        return None
    for _ in range(200):
        mid = (low + high) / 2
        f_mid = func(mid) - target
        if (f_mid > 0) == (f_low > 0):
            low, f_low = mid, f_mid
        else:
            high = mid
        if high - low < tolerance:
            break
    return (low + high) / 2


GROWTH_SEARCH = (-0.50, 0.80)


def implied_growth(price: float, i: Inputs) -> float | None:
    """Years 1 to 5 growth that makes the DCF equal today's price."""
    if i.margin <= 0 or i.revenue <= 0:
        return None
    return solve(lambda g: value_per_share(replace(i, growth=g)), price, *GROWTH_SEARCH)


def breakeven_margin(price: float, i: Inputs) -> float | None:
    """Cash margin that makes the DCF equal the price. Value is a straight line in margin."""
    unit = dcf(replace(i, margin=1.0)).enterprise_value
    if unit <= 0:
        return None
    margin = (price * i.shares + i.net_debt + i.other_claims) / unit
    return margin if 0 < margin <= 1 else None


def breakeven_wacc(price: float, i: Inputs) -> float | None:
    if i.margin <= 0:
        return None
    low = max(i.terminal_growth + 0.0025, 0.01)
    return solve(lambda w: value_per_share(replace(i, wacc=w)), price, low, 0.60)


def breakeven_terminal_growth(price: float, i: Inputs) -> float | None:
    if i.margin <= 0:
        return None
    return solve(lambda t: value_per_share(replace(i, terminal_growth=t)), price, -0.10, i.wacc - 0.0025)


# --------------------------------------------------------------------------
# Which assumption matters most, and the DCF range
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Sensitivity:
    key: str
    shock: float
    low_input: float
    high_input: float
    value_at_low: float
    value_at_high: float

    @property
    def swing(self) -> float:
        return abs(self.value_at_high - self.value_at_low)


def sensitivities(i: Inputs) -> list[Sensitivity]:
    """Move one assumption at a time by a plausible amount; biggest effect first."""
    shocks = {
        "growth": 0.02,
        "margin": min(0.02, abs(i.margin) / 5),
        "wacc": 0.01,
        "terminal_growth": 0.005,
    }
    out = []
    for key, shock in shocks.items():
        base = getattr(i, key)
        low, high = base - shock, base + shock
        if key == "wacc":
            low = max(low, i.terminal_growth + 0.005)
        if key == "terminal_growth":
            high = min(high, i.wacc - 0.005)
        out.append(Sensitivity(key, shock, low, high,
                               value_per_share(replace(i, **{key: low})),
                               value_per_share(replace(i, **{key: high}))))
    return sorted(out, key=lambda s: s.swing, reverse=True)


def dcf_range(i: Inputs, wacc_step: float = 0.01, terminal_step: float = 0.005) -> tuple[float, float]:
    """Lowest and highest value across discount rate and long-run growth combinations."""
    values = []
    for dw in (-wacc_step, 0.0, wacc_step):
        for dt in (-terminal_step, 0.0, terminal_step):
            wacc = i.wacc + dw
            terminal = min(i.terminal_growth + dt, wacc - 0.005)
            values.append(value_per_share(replace(i, wacc=wacc, terminal_growth=terminal)))
    return min(values), max(values)


# --------------------------------------------------------------------------
# Comparable companies
# --------------------------------------------------------------------------
EV_EBITDA_CAP, PE_CAP = 50.0, 80.0
MIN_PEERS = 3


def multiple(numerator: float | None, denominator: float | None) -> float | None:
    """EV/EBITDA or P/E. Negative or missing figures give None rather than a misleading ratio."""
    if numerator is None or denominator is None or numerator <= 0 or denominator <= 0:
        return None
    return numerator / denominator


def percentile(values: list[float], q: float) -> float:
    """Linear interpolation, the same method as Excel's PERCENTILE.INC."""
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def drop_outliers(values: list[float | None], cap: float) -> list[bool]:
    """True for each value worth keeping: positive, under the cap, and (5+ peers) inside 1.5 x IQR."""
    keep = [v is not None and 0 < v <= cap for v in values]
    survivors = [v for v, k in zip(values, keep) if k]
    if len(survivors) >= 5:
        q1, q3 = percentile(survivors, 0.25), percentile(survivors, 0.75)
        fence_low, fence_high = q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)
        keep = [k and fence_low <= v <= fence_high for v, k in zip(values, keep)]
    return keep


@dataclass(frozen=True)
class PeerStats:
    count: int
    p25: float
    median: float
    p75: float


def peer_stats(values: list[float | None], cap: float) -> PeerStats | None:
    kept = [v for v, k in zip(values, drop_outliers(values, cap)) if k]
    if len(kept) < MIN_PEERS:
        return None
    return PeerStats(len(kept), percentile(kept, 0.25), percentile(kept, 0.5), percentile(kept, 0.75))


def price_from_ev_ebitda(multiple_: float, ebitda: float, net_debt: float, other_claims: float,
                         shares: float) -> float:
    return (multiple_ * ebitda - net_debt - other_claims) / shares


def price_from_pe(multiple_: float, net_income: float, shares: float) -> float:
    return multiple_ * net_income / shares


# --------------------------------------------------------------------------
# Scenarios
# --------------------------------------------------------------------------
def weighted_value(values: list[float], weights: list[float]) -> float:
    """Average of the scenario values, weighted by how likely each one is."""
    total = sum(weights)
    if total <= 0:
        raise ValueError("Give at least one scenario some weight.")
    return sum(v * w for v, w in zip(values, weights)) / total


# --------------------------------------------------------------------------
# Leveraged buyout
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class LboInputs:
    price: float               # share price today
    premium: float             # paid on top of it
    shares: float
    net_debt: float            # refinanced at entry
    other_claims: float
    ebitda: float
    cash_flows: tuple[float, ...]   # before interest, one per year held
    growth: float              # EBITDA growth a year
    debt_multiple: float       # new debt / EBITDA
    interest_rate: float
    tax_rate: float
    exit_multiple: float       # EV / EBITDA when sold
    fees: float = 0.02         # share of the purchase value


@dataclass(frozen=True)
class Lbo:
    entry_value: float
    fees: float
    debt: float
    equity_in: float
    net_debt_path: list[float]   # at entry, then each year end; negative means cash has built up
    interest: list[float]
    exit_ebitda: float
    exit_value: float
    equity_out: float
    multiple_of_money: float | None
    irr: float | None


def lbo(i: LboInputs) -> Lbo:
    """Buy with debt, use every year's spare cash to repay it, sell at the end.

    Interest is charged on the opening balance, so nothing is circular.
    """
    entry = i.price * (1 + i.premium) * i.shares + i.net_debt + i.other_claims
    fees = entry * i.fees
    debt = i.debt_multiple * i.ebitda
    equity_in = entry + fees - debt
    path, interest = [debt], []
    for flow in i.cash_flows:
        charge = max(path[-1], 0.0) * i.interest_rate
        interest.append(charge)
        path.append(path[-1] + charge * (1 - i.tax_rate) - flow)
    years = len(i.cash_flows)
    exit_ebitda = i.ebitda * (1 + i.growth) ** years
    exit_value = i.exit_multiple * exit_ebitda
    equity_out = exit_value - path[-1]
    money = irr = None
    if equity_in > 0:
        money = max(equity_out, 0.0) / equity_in
        irr = money ** (1 / years) - 1 if money > 0 else -1.0
    return Lbo(entry, fees, debt, equity_in, path, interest, exit_ebitda, exit_value, equity_out, money, irr)


def lbo_price_for_return(i: LboInputs, target: float) -> float | None:
    """Most a buyer could pay per share and still earn `target` a year.

    Debt and the sale value don't depend on the price paid, so this needs no searching.
    """
    deal = lbo(i)
    if deal.equity_out <= 0:
        return None
    equity = deal.equity_out / (1 + target) ** len(i.cash_flows)
    entry = (equity + deal.debt) / (1 + i.fees)
    price = (entry - i.net_debt - i.other_claims) / i.shares
    return price if price > 0 else None


# --------------------------------------------------------------------------
# Banks and insurers: return on equity against price to book
# --------------------------------------------------------------------------
def justified_price_to_book(roe: float, cost_of_equity: float, growth: float) -> float:
    """(ROE - growth) / (cost of equity - growth), from the dividend growth model."""
    if growth >= cost_of_equity:
        raise ValueError("Long-run growth must be below the cost of equity.")
    return (roe - growth) / (cost_of_equity - growth)


def implied_roe(price_to_book: float, cost_of_equity: float, growth: float) -> float:
    """The return on equity, for ever, that today's price assumes."""
    return price_to_book * (cost_of_equity - growth) + growth


# --------------------------------------------------------------------------
# Commodity prices
# --------------------------------------------------------------------------
def margin_at_commodity_price(margin: float, price: float, reference: float, elasticity: float) -> float:
    """Cash margin when the commodity differs from the average behind `margin`.

    elasticity 1.5 means a 10% higher price lifts cash flow by 15%.
    """
    return margin * (1 + elasticity * (price / reference - 1))


def implied_commodity_price(margin: float, breakeven: float | None, reference: float,
                            elasticity: float) -> float | None:
    """The commodity price at which the DCF equals the share price."""
    if breakeven is None or margin <= 0 or elasticity <= 0:
        return None
    price = reference * (1 + (breakeven / margin - 1) / elasticity)
    return price if price > 0 else None
