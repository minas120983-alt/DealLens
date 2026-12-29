from dataclasses import replace

import pytest

import engine as e

# The worked example: £m throughout, shares in millions, no fade.
EXAMPLE = e.Inputs(revenue=1000, margin=0.10, growth=0.05, wacc=0.09, terminal_growth=0.02,
                   net_debt=300, shares=200, fade_years=0)


def test_worked_example_dcf():
    result = e.dcf(EXAMPLE)
    assert result.cash_flows[0] == pytest.approx(105)
    assert result.enterprise_value == pytest.approx(1656.27, abs=0.01)
    assert result.value_per_share == pytest.approx(6.78, abs=0.005)
    assert result.share_after_first_years == pytest.approx(0.73, abs=0.005)
    assert result.terminal_share == pytest.approx(result.share_after_first_years)


def test_worked_example_comparables():
    assert e.price_from_ev_ebitda(9, 180, 300, 0, 200) == pytest.approx(6.60)


def test_worked_example_reverse_dcf():
    growth = e.implied_growth(5.50, EXAMPLE)
    assert growth == pytest.approx(0.0107, abs=0.0005)
    assert e.value_per_share(replace(EXAMPLE, growth=growth)) == pytest.approx(5.50)


@pytest.mark.parametrize("solver, field", [
    (e.breakeven_margin, "margin"), (e.breakeven_wacc, "wacc"),
    (e.breakeven_terminal_growth, "terminal_growth")])
def test_breakevens_reproduce_the_price(solver, field):
    for base in (EXAMPLE, replace(EXAMPLE, fade_years=5)):
        answer = solver(5.50, base)
        assert answer is not None
        assert e.value_per_share(replace(base, **{field: answer})) == pytest.approx(5.50, abs=1e-6)


def test_fade_steps_evenly_to_long_run_growth():
    path = e.growth_path(0.10, 0.02, years=5, fade_years=5)
    assert path[:5] == [0.10] * 5
    assert path[5:] == pytest.approx([0.084, 0.068, 0.052, 0.036, 0.02])
    assert e.growth_path(0.10, 0.02, fade_years=0) == [0.10] * 5


def test_value_after_year_five_includes_fade_years():
    result = e.dcf(replace(EXAMPLE, fade_years=5))
    assert len(result.cash_flows) == 10
    assert result.share_after_first_years > result.terminal_share


def test_long_run_growth_must_be_below_discount_rate():
    with pytest.raises(ValueError):
        e.dcf(replace(EXAMPLE, terminal_growth=0.09))


def test_no_implied_growth_without_positive_cash_flow():
    assert e.implied_growth(5.5, replace(EXAMPLE, margin=-0.02)) is None


def test_price_out_of_reach_returns_none():
    assert e.implied_growth(10_000, EXAMPLE) is None


def test_beta_is_kept_between_limits():
    for raw, used in ((0.1, 0.6), (3.5, 2.0), (1.3, 1.3), (None, 1.0)):
        assert e.cost_of_capital(0.05, 0.046, raw, 100, 0, 0.06, 0.25).beta == used


def test_wacc_weights_equity_and_after_tax_debt():
    w = e.cost_of_capital(0.05, 0.05, 1.0, market_cap=750, debt=250, cost_of_debt=0.08, tax_rate=0.25)
    assert w.wacc == pytest.approx(0.75 * 0.10 + 0.25 * 0.08 * 0.75)


def test_cost_of_debt_is_bounded_and_flags_estimates():
    assert e.estimate_cost_of_debt(1, 1000, 0.05) == (0.05, False)
    assert e.estimate_cost_of_debt(500, 1000, 0.05) == (pytest.approx(0.10), False)
    assert e.estimate_cost_of_debt(None, 1000, 0.05) == (pytest.approx(0.065), True)


def test_unlevered_cash_flow():
    assert e.unlevered_fcf(100, -30, interest=10, tax_rate=0.25) == pytest.approx(77.5)
    assert e.unlevered_fcf(100, 30, interest=10, interest_in_operating=False) == pytest.approx(70)
    assert e.unlevered_fcf(100, 30, share_based_pay=8, subtract_share_based_pay=True) == pytest.approx(62)


def test_average_margin_uses_latest_four_years():
    assert e.average_margin([999, 10, 20, 30, 40], [100, 100, 100, 100, 100]) == pytest.approx(0.25)
    assert e.average_margin([None], [100]) is None


def test_multiples_reject_negatives():
    assert e.multiple(100, -5) is None
    assert e.multiple(-100, 5) is None
    assert e.multiple(100, 10) == 10


def test_peer_stats_drop_outliers_and_need_three():
    stats = e.peer_stats([8, 9, 10, 11, 12, 45, None, -3], e.EV_EBITDA_CAP)
    assert (stats.count, stats.median) == (5, 10)
    assert e.peer_stats([8, 9, 400], e.EV_EBITDA_CAP) is None


def test_quartiles_match_excel():
    stats = e.peer_stats([1, 2, 3, 4], e.PE_CAP)
    assert (stats.p25, stats.median, stats.p75) == pytest.approx((1.75, 2.5, 3.25))


def test_sensitivities_are_ranked_and_signed():
    ranked = e.sensitivities(EXAMPLE)
    assert [s.swing for s in ranked] == sorted((s.swing for s in ranked), reverse=True)
    by_key = {s.key: s for s in ranked}
    assert by_key["wacc"].value_at_low > by_key["wacc"].value_at_high
    assert by_key["growth"].value_at_low < by_key["growth"].value_at_high


def test_dcf_range_contains_base_case():
    low, high = e.dcf_range(EXAMPLE)
    assert low < e.value_per_share(EXAMPLE) < high
