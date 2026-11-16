"""Deterministic mock merchant portfolio for the dashboard.

The dashboard used to show hand-written numbers. This module generates a small,
reproducible merchant portfolio and pushes it through the real scoring pipeline
(``engine`` + ``cashflow`` + ``aggregator``) so every figure the UI shows is
computed by the same code paths that serve live traffic.

The data is synthetic but deterministic: the same day produces the same
merchants and the same numbers, which keeps the dashboard stable while still
exercising gap detection, volatility scoring, provider eligibility and review
routing. Nothing here is written to the decision history.

Each archetype fixes its monthly revenue shape and payout behaviour, so the
portfolio deliberately spans the range the engine is meant to separate: very
stable merchants, a growing merchant, seasonal sellers with occasional gaps,
stressed merchants that need manual review, and a merchant with too little
history to score confidently.
"""

import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from src.vamgar.aggregator import offers_for_decision
from src.vamgar.cashflow import analyze_cash_gaps, build_sales_summary
from src.vamgar.engine import score_merchant
from src.vamgar.schemas import CashGapAnalysis, CreditDecision, MerchantSalesSummary, Transaction

@dataclass(frozen=True)
class _Archetype:
    segment: str
    name: str
    base_revenue: float
    # Relative revenue per month, oldest first. Shape drives measured volatility.
    monthly_profile: tuple[float, ...]
    # Share of that month's revenue paid out to suppliers and rent.
    payout_ratio: float
    # Opening cash as a share of one month's revenue (prevents early gaps).
    opening_buffer: float
    # Payouts land on these day-of-month values; early payouts create gaps.
    payout_days: tuple[int, ...]


_ARCHETYPES = (
    _Archetype(
        segment="stable",
        name="فروشگاه فرتاک",
        base_revenue=180_000_000,
        monthly_profile=(1.00, 1.01, 0.99, 1.00, 1.02, 1.01),
        payout_ratio=0.55,
        opening_buffer=0.40,
        payout_days=(12, 20, 27),
    ),
    _Archetype(
        segment="growing",
        name="هایپر مرکزی",
        base_revenue=420_000_000,
        monthly_profile=(0.80, 0.86, 0.93, 1.00, 1.07, 1.15),
        payout_ratio=0.62,
        opening_buffer=0.25,
        payout_days=(10, 18, 26),
    ),
    _Archetype(
        segment="seasonal",
        name="کافه رستوران نارنج",
        base_revenue=260_000_000,
        monthly_profile=(1.30, 1.05, 0.78, 0.92, 1.25, 1.02),
        payout_ratio=0.74,
        opening_buffer=0.10,
        payout_days=(5, 13, 22),
    ),
    _Archetype(
        segment="stressed",
        name="پوشاک نگین",
        base_revenue=95_000_000,
        monthly_profile=(1.90, 0.30, 1.55, 0.24, 1.20, 0.22),
        payout_ratio=1.25,
        opening_buffer=0.0,
        payout_days=(1, 4, 8),
    ),
    _Archetype(
        segment="declining",
        name="لوازم خانگی پارسیان",
        base_revenue=300_000_000,
        monthly_profile=(1.25, 1.10, 0.95, 0.85, 0.78, 0.70),
        payout_ratio=0.86,
        opening_buffer=0.0,
        payout_days=(3, 11, 19),
    ),
    _Archetype(
        segment="marketplace",
        name="دیجی‌کالا فروشنده طلایی",
        base_revenue=520_000_000,
        monthly_profile=(1.00, 1.08, 1.04, 1.12, 1.06, 1.10),
        payout_ratio=0.70,
        opening_buffer=0.22,
        payout_days=(7, 15, 24),
    ),
    _Archetype(
        segment="micro",
        name="سوپرمارکت آفتاب",
        base_revenue=48_000_000,
        monthly_profile=(1.02, 0.97, 1.05, 0.99, 1.03, 1.00),
        payout_ratio=0.66,
        opening_buffer=0.18,
        payout_days=(9, 19, 26),
    ),
    _Archetype(
        segment="new",
        name="نانوایی سنگک رضوی",
        base_revenue=140_000_000,
        monthly_profile=(0.98, 1.02),
        payout_ratio=0.60,
        opening_buffer=0.30,
        payout_days=(11, 21, 28),
    ),
)


@dataclass(frozen=True)
class DemoMerchant:
    merchant_id: str
    name: str
    segment: str
    transactions: list[Transaction]


def _month_start(day: date, months_back: int) -> date:
    year, month = day.year, day.month - months_back
    while month <= 0:
        month += 12
        year -= 1
    return date(year, month, 1)


def _day_count(start: date) -> int:
    return (date(start.year + (start.month == 12), start.month % 12 + 1, 1) - start).days


def _split(total: float, weights: list[float]) -> list[float]:
    """Split an amount across weights, keeping the sum exact."""
    weight_sum = sum(weights) or 1.0
    parts = [total * weight / weight_sum for weight in weights]
    parts[-1] += total - sum(parts)
    return parts


def _build_transactions(
    merchant_id: str,
    archetype: _Archetype,
    rng: random.Random,
    last_month_end: date,
) -> list[Transaction]:
    """Daily sales plus supplier payouts across the archetype's months of data."""
    months = len(archetype.monthly_profile)
    transactions: list[Transaction] = []

    first_month = _month_start(last_month_end, months - 1)
    if archetype.opening_buffer > 0:
        transactions.append(
            Transaction(
                merchant_id=merchant_id,
                timestamp=datetime(first_month.year, first_month.month, 1, 8, 0, 0),
                amount=round(archetype.base_revenue * archetype.opening_buffer, 2),
                source="pos",
            )
        )

    for index, multiplier in enumerate(archetype.monthly_profile):
        month = _month_start(first_month, -index)
        days = _day_count(month)
        target = archetype.base_revenue * multiplier

        # Sales: most days trade, weights are uneven so some days are heavy.
        trading_days = [
            day
            for day in range(1, days + 1)
            if rng.random() < 0.88 and not (day == days and days > 28)
        ] or [1]
        weights = [rng.uniform(0.6, 2.0) for _ in trading_days]
        for day, amount in zip(trading_days, _split(target, weights)):
            if amount <= 0:
                continue
            transactions.append(
                Transaction(
                    merchant_id=merchant_id,
                    timestamp=datetime(month.year, month.month, day, rng.choice((10, 12, 16, 19)), 0, 0),
                    amount=round(amount, 2),
                    source=rng.choice(("pos", "pos", "psp", "marketplace")),
                )
            )

        # Payouts: clustered on fixed days so early-month cash pressure is real.
        payout_total = target * archetype.payout_ratio
        payout_weights = [rng.uniform(0.8, 1.2) for _ in archetype.payout_days]
        for day, amount in zip(archetype.payout_days, _split(payout_total, payout_weights)):
            if day > days:
                continue
            transactions.append(
                Transaction(
                    merchant_id=merchant_id,
                    timestamp=datetime(month.year, month.month, day, 9, 0, 0),
                    amount=-round(amount, 2),
                    source="psp",
                )
            )

    transactions.sort(key=lambda tx: (tx.timestamp, tx.amount))
    return transactions


def build_portfolio(today: date | None = None, size: int = 8) -> list[DemoMerchant]:
    """Deterministic merchant portfolio for the given day."""
    today = today or date.today()
    last_month_end = _month_start(today, 1) - timedelta(days=1)
    portfolio: list[DemoMerchant] = []

    for index in range(size):
        archetype = _ARCHETYPES[index % len(_ARCHETYPES)]
        merchant_id = f"merchant-{1042 + index}"
        rng = random.Random(f"{merchant_id}-{today.isoformat()}")
        transactions = _build_transactions(merchant_id, archetype, rng, last_month_end)
        portfolio.append(
            DemoMerchant(
                merchant_id=merchant_id,
                name=archetype.name,
                segment=archetype.segment,
                transactions=transactions,
            )
        )
    return portfolio


def evaluate_merchant(
    merchant: DemoMerchant,
) -> tuple[MerchantSalesSummary, CashGapAnalysis, CreditDecision]:
    """Run one demo merchant through the real summary → gap → decision pipeline."""
    summary = build_sales_summary(merchant.merchant_id, merchant.transactions)
    analysis = analyze_cash_gaps(merchant.merchant_id, merchant.transactions)
    decision = score_merchant(summary, analysis)
    return summary, analysis, decision


def portfolio_snapshot(today: date | None = None, size: int = 8) -> dict:
    """Aggregate the demo portfolio into dashboard-ready metrics.

    Every number below is derived from engine output, not hardcoded: totals,
    averages, provider coverage, the review queue and the monthly revenue
    series used by the overview chart.
    """
    today = today or date.today()
    portfolio = build_portfolio(today, size)

    merchants = []
    total_limit = 0.0
    risk_scores: list[float] = []
    review_queue = []
    provider_matches: dict[str, int] = {}
    monthly_revenue: dict[str, float] = {}
    gap_days = 0
    deepest_gap = 0.0

    for merchant in portfolio:
        summary, analysis, decision = evaluate_merchant(merchant)
        offers = offers_for_decision(decision)

        total_limit += decision.recommended_credit_limit
        risk_scores.append(decision.risk_score)
        gap_days += analysis.total_days_in_gap
        deepest_gap = max(deepest_gap, analysis.max_gap_depth)
        if decision.review_required:
            review_queue.append(
                {
                    "merchant_id": decision.merchant_id,
                    "name": merchant.name,
                    "risk_score": decision.risk_score,
                    "reasons": decision.review_reasons,
                }
            )

        for offer in offers:
            if offer.eligible:
                provider_matches[offer.provider_name] = provider_matches.get(offer.provider_name, 0) + 1

        for tx in merchant.transactions:
            if tx.amount > 0:
                key = f"{tx.timestamp.year}-{tx.timestamp.month:02d}"
                monthly_revenue[key] = monthly_revenue.get(key, 0.0) + tx.amount

        merchants.append(
            {
                "merchant_id": merchant.merchant_id,
                "name": merchant.name,
                "segment": merchant.segment,
                "monthly_revenue_avg": summary.monthly_revenue_avg,
                "revenue_volatility": summary.revenue_volatility,
                "months_of_history": summary.months_of_history,
                "risk_score": decision.risk_score,
                "credit_limit": decision.recommended_credit_limit,
                "repayment_model": decision.repayment_model,
                "reason_codes": decision.reason_codes,
                "review_required": decision.review_required,
                "review_reasons": decision.review_reasons,
                "gap_events": len(analysis.gap_events),
                "total_days_in_gap": analysis.total_days_in_gap,
                "max_gap_depth": analysis.max_gap_depth,
                "gap_frequency_per_month": analysis.gap_frequency_per_month,
                "eligible_providers": sum(1 for offer in offers if offer.eligible),
                "best_offer": next(
                    (
                        {
                            "provider_name": offer.provider_name,
                            "offered_credit_limit": offer.offered_credit_limit,
                            "estimated_fee_rate": offer.estimated_fee_rate,
                            "decision_sla_hours": offer.decision_sla_hours,
                        }
                        for offer in offers
                        if offer.eligible
                    ),
                    None,
                ),
            }
        )

    series = [
        {"month": month, "revenue": round(value, 2)}
        for month, value in sorted(monthly_revenue.items())
    ]

    return {
        "generated_for": today.isoformat(),
        "merchant_count": len(merchants),
        "total_credit_limit": round(total_limit, 2),
        "average_credit_limit": round(total_limit / len(merchants), 2) if merchants else 0.0,
        "average_risk_score": round(sum(risk_scores) / len(risk_scores), 4) if risk_scores else 0.0,
        "review_queue_size": len(review_queue),
        "review_queue": review_queue,
        "provider_coverage": sorted(
            (
                {"provider_name": name, "eligible_merchants": count}
                for name, count in provider_matches.items()
            ),
            key=lambda item: item["eligible_merchants"],
            reverse=True,
        ),
        "total_days_in_gap": gap_days,
        "deepest_gap": round(deepest_gap, 2),
        "monthly_revenue": series,
        # Raw per-merchant series so the dashboard can re-run provider matching
        # on the same numbers instead of inventing a second dataset.
        "transactions": {
            merchant.merchant_id: [
                {
                    "timestamp": tx.timestamp.isoformat(),
                    "amount": tx.amount,
                    "source": tx.source.value,
                }
                for tx in merchant.transactions
            ]
            for merchant in portfolio
        },
        "merchants": sorted(merchants, key=lambda item: item["risk_score"]),
    }
