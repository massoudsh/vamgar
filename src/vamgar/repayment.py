"""Repayment planning, affordability gating, tiered offers and early settlement.

The scoring engine answers "how much and on what terms" but stops there. Lenders
that win merchant business (Wayflyer, Shopify Capital, Digipay's early
settlement for marketplace sellers) answer the follow-up questions merchants
actually ask: what do I pay each week, can I afford it without breaking my
working capital, what happens if I pay it back early.

This module turns a :class:`CreditDecision` into those answers:

1. ``build_repayment_plan`` — a concrete weekly schedule for either fixed
   instalments or a revenue-share holdback, with total cost and an approximate
   APR.
2. ``check_affordability`` — replays the merchant's own daily cash flow with the
   repayment schedule applied and reports the debt-service coverage, the share
   of daily revenue consumed, and how many *extra* cash-gap days the plan would
   create compared with the merchant's history.
3. ``build_tiers`` — conservative / recommended / stretch limits, each with its
   own affordability verdict, so the merchant can choose rather than take one
   number.
4. ``early_settlement_options`` — pro-rata fee relief when the advance is
   cleared ahead of schedule.

All arithmetic is deterministic and derived from raw transactions; nothing here
invents a projection unrelated to the merchant's observed cash flow.
"""

from collections import defaultdict
from datetime import date, timedelta
from math import ceil
from statistics import mean

from src.vamgar.aggregator import PROVIDER_PROFILES, offers_for_decision
from src.vamgar.cashflow import (
    analyze_cash_gaps,
    build_sales_summary,
    compute_running_balance,
    daily_net_cashflow,
    detect_cash_gaps,
)
from src.vamgar.engine import score_merchant
from src.vamgar.schemas import (
    AdvanceProjection,
    AdvanceProjectionRequest,
    AdvanceState,
    AffordabilityCheck,
    CreditDecision,
    EarlySettlementOption,
    MerchantTransactionBatch,
    OfferTier,
    PlanInstalment,
    RepaymentPlan,
    TieredPlanResponse,
    Transaction,
)

# A holdback above this share of daily sales is not considered servicable.
MAX_HOLDBACK_RATE = 0.20
# Minimum debt-service coverage ratio before a plan is blocked outright.
MIN_DSCR = 1.5
# Coverage below this is allowed but flagged as a warning.
COMFORTABLE_DSCR = 2.0
# Creating more than this many extra cash-gap days means the plan is unsafe.
MAX_EXTRA_GAP_DAYS = 10
# Share of the unearned fee refunded when a merchant settles early.
EARLY_EXIT_DISCOUNT = 0.5
# Tier layout: name -> multiplier on the engine's recommended limit.
TIER_MULTIPLIERS = (("conservative", 0.6), ("recommended", 1.0), ("stretch", 1.25))
DEFAULT_FEE_RATE = 0.045
# First slice of the history used as the revenue baseline for trend detection.
BASELINE_SHARE = 0.5


def _calendar_inflows(transactions: list[Transaction]) -> list[tuple[date, float]]:
    """Gross daily sales across the full calendar, zero on closed days.

    Zero days matter: a merchant that trades four days a week has a lower
    average daily revenue than the same volume spread over seven days, and the
    holdback has to be sized against the days that actually produce cash.
    """
    if not transactions:
        return []
    daily_sales: dict[date, float] = defaultdict(float)
    for tx in transactions:
        if tx.amount > 0:
            daily_sales[tx.timestamp.date()] += tx.amount
    start = min(tx.timestamp.date() for tx in transactions)
    end = max(tx.timestamp.date() for tx in transactions)
    filled = []
    current = start
    while current <= end:
        filled.append((current, daily_sales.get(current, 0.0)))
        current += timedelta(days=1)
    return filled


def average_daily_revenue(transactions: list[Transaction]) -> float:
    series = _calendar_inflows(transactions)
    if not series:
        return 0.0
    return sum(amount for _, amount in series) / len(series)


def average_daily_net_cashflow(transactions: list[Transaction]) -> float:
    """Free cash flow per calendar day: sales minus supplier and rent payouts.

    Affordability is measured against this, not gross revenue. A merchant whose
    payouts consume most of sales has a high revenue figure and almost no
    capacity to service debt, and a gross-revenue ratio would hide that.
    """
    net_daily = daily_net_cashflow(transactions)
    if not net_daily:
        return 0.0
    span_days = (max(net_daily) - min(net_daily)).days + 1
    return sum(net_daily.values()) / max(span_days, 1)


def _weekly_instalments(
    total: float, principal: float, term_days: int, start: date
) -> list[PlanInstalment]:
    weeks = max(1, ceil(term_days / 7))
    per_week = total / weeks if weeks else total
    instalments: list[PlanInstalment] = []
    cumulative = 0.0
    for index in range(weeks):
        due = start + timedelta(days=min(7 * (index + 1), term_days))
        amount = round(per_week, 2)
        if index == weeks - 1:
            amount = round(total - cumulative, 2)
        cumulative = round(cumulative + amount, 2)
        instalments.append(
            PlanInstalment(due_date=due, amount=amount, cumulative=min(cumulative, total))
        )
    return instalments


def build_repayment_plan(
    merchant_id: str,
    principal: float,
    fee_rate: float,
    term_days: int,
    repayment_model: str,
    avg_daily_revenue: float,
    start_date: date,
    max_holdback_rate: float = MAX_HOLDBACK_RATE,
) -> RepaymentPlan:
    """Build a concrete schedule for the requested principal and terms.

    * ``fixed`` — equal weekly instalments across the term.
    * ``revenue_share`` — a percentage of each day's sales, capped at
      ``max_holdback_rate``; the schedule shows weekly buckets and the term is
      whatever it takes to clear the balance at that holdback.
    """
    principal = max(principal, 0.0)
    term_days = max(1, term_days)
    fee_rate = max(fee_rate, 0.0)
    total = round(principal * (1 + fee_rate), 2)
    total_fee = round(total - principal, 2)

    if repayment_model == "revenue_share":
        daily_need = total / term_days
        if avg_daily_revenue > 0:
            holdback = min(max_holdback_rate, max(daily_need / avg_daily_revenue, 0.01))
        else:
            holdback = max_holdback_rate
        daily_collection = max(holdback * avg_daily_revenue, 1e-9)
        days = max(1, ceil(total / daily_collection))
        instalments: list[PlanInstalment] = []
        cumulative = 0.0
        day_cursor = 0
        while cumulative < total - 1e-9 and day_cursor < days:
            week_end = min(day_cursor + 7, days)
            bucket_days = week_end - day_cursor
            amount = min(daily_collection * bucket_days, total - cumulative)
            cumulative = round(cumulative + amount, 2)
            instalments.append(
                PlanInstalment(
                    due_date=start_date + timedelta(days=week_end),
                    amount=round(amount, 2),
                    cumulative=min(cumulative, total),
                    revenue_share_rate=round(holdback, 4),
                )
            )
            day_cursor = week_end
        projected_completion = start_date + timedelta(days=days)
    else:
        days = term_days
        holdback = None
        instalments = _weekly_instalments(total, principal, term_days, start_date)
        projected_completion = start_date + timedelta(days=term_days)

    # Flat-fee annualisation against an average outstanding balance of ~half the
    # principal. Uses the actual duration (a holdback cap can stretch a
    # revenue-share plan past the requested term). Standard shortcut, so the
    # field is labelled approximate in the schema.
    effective_apr = round(fee_rate * 365 / days * 2, 4)

    return RepaymentPlan(
        merchant_id=merchant_id,
        principal=round(principal, 2),
        repayment_model=repayment_model,
        term_days=days,
        fee_rate=fee_rate,
        total_repayment=total,
        total_fee=total_fee,
        effective_apr=effective_apr,
        holdback_rate=round(holdback, 4) if holdback is not None else None,
        projected_completion=projected_completion,
        instalments=instalments,
    )


def _stressed_gap_days(
    transactions: list[Transaction], plan: RepaymentPlan
) -> tuple[int, int]:
    """Return (baseline_gap_days, stressed_gap_days).

    The stressed run replays the merchant's real daily net cash flow and
    subtracts the plan's collections on top of it, so it answers the question
    "would this repayment create new cash gaps?" rather than a generic ratio.
    """
    net_daily = daily_net_cashflow(transactions)
    if not net_daily:
        return 0, 0
    start, end = min(net_daily), max(net_daily)
    filled = []
    current = start
    while current <= end:
        filled.append((current, net_daily.get(current, 0.0)))
        current += timedelta(days=1)

    baseline_gaps = detect_cash_gaps(compute_running_balance(filled))
    baseline_days = sum(event.duration_days for event in baseline_gaps)

    collections: dict[date, float] = defaultdict(float)
    if plan.repayment_model == "revenue_share" and plan.holdback_rate:
        inflows = dict(_calendar_inflows(transactions))
        for day, inflow in inflows.items():
            collections[day] += plan.holdback_rate * inflow
    else:
        # Replay the fixed weekly schedule across the *observed* window rather
        # than its future due dates, otherwise every instalment would fall
        # outside the history and the stress test would measure nothing.
        weeks = max(1, ceil(plan.term_days / 7))
        per_week = plan.total_repayment / weeks
        for index in range(weeks):
            offset = min(7 * (index + 1), plan.term_days) - 1
            day = start + timedelta(days=offset)
            if day <= end:
                collections[day] += per_week

    stressed, balance = [], 0.0
    for day, net in filled:
        balance += net - collections.get(day, 0.0)
        stressed.append((day, balance))
    stressed_days = sum(event.duration_days for event in detect_cash_gaps(stressed))
    return baseline_days, stressed_days


def check_affordability(plan: RepaymentPlan, transactions: list[Transaction]) -> AffordabilityCheck:
    """Gate a plan on coverage and on the cash gaps it would introduce."""
    avg_net = average_daily_net_cashflow(transactions)
    daily_obligation = plan.total_repayment / max(plan.term_days, 1)
    if avg_net <= 0:
        # No free cash flow at all: any repayment has to be funded from new debt.
        share = 1.0
        dscr = 0.0
    else:
        share = daily_obligation / avg_net
        dscr = 1 / share if share > 0 else 0.0

    baseline_days, stressed_days = _stressed_gap_days(transactions, plan)
    extra_days = max(0, stressed_days - baseline_days)

    blocking_reasons: list[str] = []
    warnings: list[str] = []
    if dscr < MIN_DSCR:
        blocking_reasons.append("dscr_below_minimum")
    elif dscr < COMFORTABLE_DSCR:
        warnings.append("tight_debt_service_coverage")
    if extra_days > MAX_EXTRA_GAP_DAYS:
        blocking_reasons.append("plan_creates_new_cash_gaps")
    elif extra_days > 0:
        warnings.append("adds_cash_gap_days")
    if plan.holdback_rate is not None and plan.holdback_rate >= MAX_HOLDBACK_RATE:
        warnings.append("holdback_at_cap")
    if plan.repayment_model == "revenue_share" and plan.term_days > 180:
        warnings.append("long_projected_term")

    return AffordabilityCheck(
        affordable=not blocking_reasons,
        dscr=round(dscr, 4),
        daily_obligation_share=round(share, 4),
        baseline_gap_days=baseline_days,
        stressed_gap_days=stressed_days,
        extra_gap_days=extra_days,
        warnings=warnings,
        blocking_reasons=blocking_reasons,
    )


def resolve_provider(decision: CreditDecision, provider_id: str | None = None):
    """Return the requested provider offer if eligible, else the best eligible one."""
    offers = offers_for_decision(decision)
    if provider_id:
        for offer in offers:
            if offer.provider_id == provider_id and offer.eligible:
                return offer
        return None
    for offer in offers:
        if offer.eligible:
            return offer
    return None


def max_affordable_principal(
    transactions: list[Transaction],
    repayment_model: str,
    fee_rate: float,
    term_days: int,
    cap: float,
    start_date: date,
    avg_daily_revenue: float,
    iterations: int = 24,
) -> float:
    """Largest principal at ``term_days`` that passes the affordability gate.

    Binary search rather than a closed form, because the gate combines a
    coverage ratio with a replay of the merchant's real cash flow and the
    holdback cap makes the relationship non-linear. Returns 0 when even a token
    amount fails.
    """
    if cap <= 0:
        return 0.0

    def affordable(principal: float) -> bool:
        plan = build_repayment_plan(
            "probe",
            principal,
            fee_rate,
            term_days,
            repayment_model,
            avg_daily_revenue,
            start_date,
        )
        return check_affordability(plan, transactions).affordable

    if affordable(cap):
        return round(cap, 2)
    low, high = 0.0, cap
    for _ in range(iterations):
        mid = (low + high) / 2
        if mid <= 0:
            break
        if affordable(mid):
            low = mid
        else:
            high = mid
    # Never propose a principal that failed the gate by a rounding hair.
    return round(low, 2) if low > 0 and affordable(low * 0.999) else 0.0


def build_tiers(
    batch: MerchantTransactionBatch,
    provider_id: str | None = None,
    term_days: int = 90,
    start_date: date | None = None,
) -> TieredPlanResponse:
    """Score the merchant, then offer conservative / recommended / stretch limits.

    The tier ladder is anchored on what the merchant can actually service: the
    engine's limit is a ceiling, and :func:`max_affordable_principal` finds the
    largest amount that passes the gate at this term. Tiers are 0.6x / 1.0x /
    1.25x that amount, so the recommended tier is affordable by construction
    while the stretch tier is allowed to fail and be labelled as such.

    When even a token amount fails (no free cash flow), the ladder falls back to
    the engine ceiling and every tier reports unaffordable, with the blocking
    reasons kept on the response.
    """
    transactions = batch.transactions
    merchant_id = batch.merchant_id
    summary = build_sales_summary(merchant_id, transactions)
    analysis = analyze_cash_gaps(merchant_id, transactions)
    decision = score_merchant(summary, analysis)

    provider = resolve_provider(decision, provider_id)
    fee_rate = provider.estimated_fee_rate if provider else DEFAULT_FEE_RATE
    ceiling = min(decision.recommended_credit_limit, summary.monthly_revenue_avg)
    start = start_date or max(tx.timestamp.date() for tx in transactions)
    avg_revenue = average_daily_revenue(transactions)

    serviceable = max_affordable_principal(
        transactions,
        decision.repayment_model,
        fee_rate,
        term_days,
        ceiling,
        start,
        avg_revenue,
    )
    base_limit = serviceable if serviceable > 0 else ceiling

    tiers: list[OfferTier] = []
    plans: dict[str, tuple[RepaymentPlan, AffordabilityCheck]] = {}
    for name, multiplier in TIER_MULTIPLIERS:
        principal = round(min(base_limit * multiplier, summary.monthly_revenue_avg), 2)
        plan = build_repayment_plan(
            merchant_id,
            principal,
            fee_rate,
            term_days,
            decision.repayment_model,
            avg_revenue,
            start,
        )
        affordability = check_affordability(plan, transactions)
        plans[name] = (plan, affordability)
        tiers.append(
            OfferTier(
                tier=name,
                principal=plan.principal,
                repayment_model=plan.repayment_model,
                term_days=plan.term_days,
                fee_rate=plan.fee_rate,
                total_fee=plan.total_fee,
                affordable=affordability.affordable,
                dscr=affordability.dscr,
                projected_completion=plan.projected_completion,
                warnings=affordability.warnings,
            )
        )

    affordable = [tier.tier for tier in tiers if tier.affordable]
    if "recommended" in affordable:
        chosen = "recommended"
    elif "conservative" in affordable:
        chosen = "conservative"
    elif affordable:
        chosen = affordable[-1]
    else:
        chosen = "conservative"

    # When nothing passes the gate the plan shown is still the conservative one,
    # so the caller can see the blocking reasons instead of an empty response.
    plan, affordability = plans[chosen]
    return TieredPlanResponse(
        merchant_id=merchant_id,
        recommended_tier=chosen if affordable else "none",
        base_limit=round(base_limit, 2),
        affordable_principal=round(serviceable, 2),
        tiers=tiers,
        plan=plan,
        affordability=affordability,
        early_settlement=early_settlement_options(plan),
    )


def early_settlement_options(
    plan: RepaymentPlan, checkpoints: tuple[float, ...] = (0.25, 0.5, 0.75)
) -> list[EarlySettlementOption]:
    """Fee relief at 25% / 50% / 75% through the term.

    The flat fee is earned pro rata over time, so settling early refunds part of
    the unearned fee. ``EARLY_EXIT_DISCOUNT`` is the share of that unearned fee
    the lender waives — the lever Digipay and Wayflyer both use to encourage
    early exit.
    """
    options: list[EarlySettlementOption] = []
    for fraction in checkpoints:
        fraction = min(max(fraction, 0.0), 1.0)
        days = round(plan.term_days * fraction)
        remaining_principal = plan.principal * (1 - fraction)
        unearned_fee = plan.total_fee * (1 - fraction)
        savings = unearned_fee * EARLY_EXIT_DISCOUNT
        settlement = remaining_principal + unearned_fee - savings
        options.append(
            EarlySettlementOption(
                settle_after_days=days,
                remaining_principal=round(remaining_principal, 2),
                unearned_fee=round(unearned_fee, 2),
                exit_discount_rate=EARLY_EXIT_DISCOUNT,
                settlement_amount=round(settlement, 2),
                savings=round(savings, 2),
            )
        )
    return options


def _daily_average_over(series: list[tuple[date, float]], start: date, end: date) -> float:
    window = [amount for day, amount in series if start <= day <= end]
    return mean(window) if window else 0.0


def project_advance(
    advance: AdvanceState, transactions: list[Transaction], today: date | None = None
) -> AdvanceProjection:
    """Project an active advance's completion from recent observed revenue.

    Mirrors the servicing/collections view rival platforms give lenders: it
    compares the collection rate implied by the latest 30 days of sales with
    the schedule, and flags the advance when revenue has fallen far enough that
    it will miss the expected completion date.

    The observation window is anchored on the newest transaction (not on
    ``today``), so a caller passing a status date ahead of the available data
    still gets a meaningful reading instead of an empty window.
    """
    if today is None:
        today = max(tx.timestamp.date() for tx in transactions)
    observation_end = min(today, max(tx.timestamp.date() for tx in transactions))
    series = _calendar_inflows(transactions)
    recent_start = observation_end - timedelta(days=29)
    baseline_end = recent_start - timedelta(days=1)
    recent_daily = _daily_average_over(series, recent_start, observation_end)
    baseline_daily = _daily_average_over(series, date.min, baseline_end)

    trend = (recent_daily - baseline_daily) / baseline_daily if baseline_daily > 0 else 0.0

    total_due = advance.principal * (1 + advance.fee_rate)
    outstanding = max(total_due - advance.repaid_to_date, 0.0)
    expected_completion = advance.started_on + timedelta(days=advance.term_days)
    elapsed = max((today - advance.started_on).days, 0)
    expected_remaining_days = max(advance.term_days - elapsed, 0)

    if advance.repayment_model == "revenue_share":
        rate = advance.holdback_rate if advance.holdback_rate is not None else 0.1
        daily_collection = rate * recent_daily
    else:
        daily_collection = total_due / advance.term_days

    signals: list[str] = []
    if daily_collection > 0:
        projected_days = ceil(outstanding / daily_collection)
        projected_completion = today + timedelta(days=projected_days)
    else:
        projected_days = None
        projected_completion = None
        signals.append("no_recent_collection")

    if projected_days is None:
        days_off = expected_remaining_days
        at_risk = True
    else:
        days_off = projected_days - expected_remaining_days
        at_risk = projected_days > expected_remaining_days * 1.15

    if trend <= -0.25:
        signals.append("revenue_declining")
        at_risk = True
    elif trend >= 0.1:
        signals.append("revenue_growing")
    if elapsed > advance.term_days and outstanding > 0:
        signals.append("past_term")
        at_risk = True
    if recent_daily == 0:
        signals.append("no_recent_sales")
    if not at_risk and days_off <= 3:
        signals.append("on_schedule")

    return AdvanceProjection(
        merchant_id=advance.merchant_id,
        on_track=not at_risk,
        at_risk=at_risk,
        collected_to_date=round(advance.repaid_to_date, 2),
        outstanding=round(outstanding, 2),
        expected_completion=expected_completion,
        projected_completion=projected_completion,
        days_off_schedule=days_off,
        recent_daily_revenue=round(recent_daily, 2),
        baseline_daily_revenue=round(baseline_daily, 2),
        revenue_trend=round(trend, 4),
        signals=signals,
    )


def project_advance_from_request(request: AdvanceProjectionRequest) -> AdvanceProjection:
    return project_advance(request.advance, request.transactions, request.today)
