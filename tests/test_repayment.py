from datetime import date, timedelta

import pytest

from src.vamgar.demo import build_portfolio, evaluate_merchant
from src.vamgar.repayment import (
    MAX_HOLDBACK_RATE,
    average_daily_revenue,
    build_repayment_plan,
    build_tiers,
    check_affordability,
    early_settlement_options,
    max_affordable_principal,
    project_advance,
)
from src.vamgar.schemas import AdvanceState, MerchantTransactionBatch

TODAY = date(2026, 11, 30)


@pytest.fixture(scope="module")
def stable_merchant():
    return next(m for m in build_portfolio(TODAY) if m.segment == "stable")


@pytest.fixture(scope="module")
def stressed_merchant():
    return next(m for m in build_portfolio(TODAY) if m.segment == "stressed")


def _batch(merchant) -> MerchantTransactionBatch:
    return MerchantTransactionBatch(merchant_id=merchant.merchant_id, transactions=merchant.transactions)


def _fixed_plan(merchant, amount, term_days=90):
    return build_repayment_plan(
        merchant.merchant_id,
        amount,
        0.045,
        term_days,
        "fixed",
        average_daily_revenue(merchant.transactions),
        TODAY,
    )


# --- repayment schedule -------------------------------------------------------


def test_fixed_plan_instalments_sum_to_total_repayment(stable_merchant):
    plan = _fixed_plan(stable_merchant, 100_000_000)

    assert plan.total_repayment == pytest.approx(104_500_000, rel=1e-6)
    assert plan.total_fee == pytest.approx(4_500_000, rel=1e-6)
    assert sum(instalment.amount for instalment in plan.instalments) == pytest.approx(
        plan.total_repayment, rel=1e-6
    )
    assert plan.instalments[-1].cumulative == pytest.approx(plan.total_repayment, rel=1e-6)
    assert plan.holdback_rate is None


def test_revenue_share_holdback_never_exceeds_cap(stable_merchant):
    plan = build_repayment_plan(
        stable_merchant.merchant_id,
        900_000_000,
        0.045,
        30,
        "revenue_share",
        average_daily_revenue(stable_merchant.transactions),
        TODAY,
    )

    assert plan.holdback_rate is not None
    assert plan.holdback_rate <= MAX_HOLDBACK_RATE
    # Hitting the cap must stretch the term rather than break the cap.
    assert plan.term_days > 30
    assert all(i.revenue_share_rate == plan.holdback_rate for i in plan.instalments)


def test_effective_apr_uses_actual_duration(stable_merchant):
    short = _fixed_plan(stable_merchant, 100_000_000, term_days=30)
    long = _fixed_plan(stable_merchant, 100_000_000, term_days=180)

    assert short.effective_apr > long.effective_apr


# --- affordability ------------------------------------------------------------


def test_affordability_blocks_unsafe_plan(stable_merchant):
    plan = _fixed_plan(stable_merchant, 900_000_000, term_days=21)
    check = check_affordability(plan, stable_merchant.transactions)

    assert check.affordable is False
    assert "dscr_below_minimum" in check.blocking_reasons
    assert check.dscr < 1.5


def test_affordability_measures_net_cashflow_not_gross_revenue(stressed_merchant):
    """A merchant whose payouts consume its sales must not look creditworthy."""
    plan = _fixed_plan(stressed_merchant, 50_000_000, term_days=90)
    check = check_affordability(plan, stressed_merchant.transactions)

    assert check.affordable is False
    assert check.dscr == 0.0 or check.dscr < 1.5


def test_affordability_passes_modest_plan(stable_merchant):
    plan = _fixed_plan(stable_merchant, 20_000_000, term_days=120)
    check = check_affordability(plan, stable_merchant.transactions)

    assert check.affordable is True
    assert check.blocking_reasons == []
    assert check.dscr >= 1.5


def test_extra_gap_days_are_detected_for_aggressive_plans(stable_merchant):
    gentle = check_affordability(_fixed_plan(stable_merchant, 10_000_000, 120), stable_merchant.transactions)
    aggressive = check_affordability(
        _fixed_plan(stable_merchant, 400_000_000, 30), stable_merchant.transactions
    )

    assert aggressive.extra_gap_days > gentle.extra_gap_days


# --- tiers --------------------------------------------------------------------


def test_tiers_anchor_on_serviceable_amount(stable_merchant):
    response = build_tiers(_batch(stable_merchant), term_days=90)

    assert response.affordable_principal > 0
    assert response.recommended_tier == "recommended"
    by_name = {tier.tier: tier for tier in response.tiers}
    assert by_name["recommended"].affordable is True
    assert by_name["conservative"].affordable is True
    # The stretch tier deliberately exceeds what the gate allows.
    assert by_name["stretch"].affordable is False
    assert by_name["conservative"].principal < by_name["recommended"].principal
    assert response.plan.principal == pytest.approx(by_name["recommended"].principal)


def test_tiers_report_no_affordable_option_when_cashflow_is_negative(stressed_merchant):
    response = build_tiers(_batch(stressed_merchant), term_days=90)

    assert response.recommended_tier == "none"
    assert response.affordable_principal == 0
    assert all(tier.affordable is False for tier in response.tiers)
    # The conservative plan is still returned so blockers are visible.
    assert response.affordability.blocking_reasons


def test_max_affordable_principal_is_bounded_and_monotonic(stable_merchant):
    cap = 500_000_000
    serviceable = max_affordable_principal(
        stable_merchant.transactions,
        "fixed",
        0.045,
        90,
        cap,
        TODAY,
        average_daily_revenue(stable_merchant.transactions),
    )

    assert 0 < serviceable <= cap
    # Just under the limit passes, just over it fails.
    below = _fixed_plan(stable_merchant, serviceable * 0.95)
    above = _fixed_plan(stable_merchant, min(serviceable * 1.5, cap))
    assert check_affordability(below, stable_merchant.transactions).affordable is True
    assert check_affordability(above, stable_merchant.transactions).affordable is False


# --- early settlement ---------------------------------------------------------


def test_early_settlement_gets_cheaper_over_time(stable_merchant):
    plan = _fixed_plan(stable_merchant, 100_000_000)
    options = early_settlement_options(plan)

    assert [o.settle_after_days for o in options] == sorted(o.settle_after_days for o in options)
    assert all(o.savings >= 0 for o in options)
    assert all(o.settlement_amount < plan.total_repayment for o in options)
    # Settling later means less remaining principal but also less fee relief.
    assert options[0].savings > options[-1].savings
    assert options[0].settlement_amount > options[-1].settlement_amount


# --- active advance monitoring ------------------------------------------------


def test_advance_projection_flags_declining_revenue(stressed_merchant):
    advance = AdvanceState(
        merchant_id=stressed_merchant.merchant_id,
        principal=50_000_000,
        fee_rate=0.045,
        repaid_to_date=15_000_000,
        started_on=TODAY - timedelta(days=30),
        term_days=90,
        repayment_model="revenue_share",
        holdback_rate=0.1,
    )
    projection = project_advance(advance, stressed_merchant.transactions, TODAY)

    assert projection.at_risk is True
    assert "revenue_declining" in projection.signals
    assert projection.outstanding == pytest.approx(50_000_000 * 1.045 - 15_000_000, rel=1e-6)


def test_advance_projection_on_track_for_healthy_merchant(stable_merchant):
    advance = AdvanceState(
        merchant_id=stable_merchant.merchant_id,
        principal=30_000_000,
        fee_rate=0.045,
        repaid_to_date=15_000_000,
        started_on=TODAY - timedelta(days=30),
        term_days=90,
        repayment_model="fixed",
    )
    projection = project_advance(advance, stable_merchant.transactions, TODAY)

    assert projection.at_risk is False
    assert projection.projected_completion is not None
    assert projection.on_track is True


def test_advance_projection_handles_missing_recent_sales(stable_merchant):
    """A status date well past the data must not crash or produce a false all-clear."""
    advance = AdvanceState(
        merchant_id=stable_merchant.merchant_id,
        principal=30_000_000,
        fee_rate=0.045,
        repaid_to_date=5_000_000,
        started_on=TODAY - timedelta(days=200),
        term_days=90,
        repayment_model="revenue_share",
        holdback_rate=0.1,
    )
    projection = project_advance(advance, stable_merchant.transactions, TODAY + timedelta(days=120))

    assert projection.recent_daily_revenue >= 0
    assert "past_term" in projection.signals
