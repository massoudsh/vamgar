from datetime import date

from src.vamgar.demo import build_portfolio, portfolio_snapshot


def test_portfolio_is_deterministic_for_the_same_day():
    day = date(2026, 9, 30)
    first = portfolio_snapshot(day)
    second = portfolio_snapshot(day)

    assert first == second
    assert first["generated_for"] == "2026-09-30"


def test_portfolio_metrics_are_derived_from_engine_output():
    snapshot = portfolio_snapshot(date(2026, 9, 30), size=8)
    merchants = snapshot["merchants"]

    assert snapshot["merchant_count"] == len(merchants) == 8
    assert snapshot["total_credit_limit"] == round(
        sum(merchant["credit_limit"] for merchant in merchants), 2
    )
    assert snapshot["average_risk_score"] == round(
        sum(merchant["risk_score"] for merchant in merchants) / len(merchants), 4
    )
    assert snapshot["review_queue_size"] == sum(1 for m in merchants if m["review_required"])
    assert snapshot["total_days_in_gap"] == sum(m["total_days_in_gap"] for m in merchants)


def test_portfolio_spans_a_useful_risk_range():
    merchants = portfolio_snapshot(date(2026, 9, 30))["merchants"]
    scores = [merchant["risk_score"] for merchant in merchants]

    assert min(scores) < 0.2
    assert max(scores) > 0.4
    # Some merchants have cash gaps, some do not: the demo must exercise both paths.
    assert any(merchant["gap_events"] > 0 for merchant in merchants)
    assert any(merchant["gap_events"] == 0 for merchant in merchants)


def test_merchant_ids_align_with_their_transaction_series():
    snapshot = portfolio_snapshot(date(2026, 9, 30))

    assert set(snapshot["transactions"]) == {m["merchant_id"] for m in snapshot["merchants"]}
    for merchant_id, transactions in snapshot["transactions"].items():
        assert transactions
        assert all(item["timestamp"] and item["source"] for item in transactions)


def test_monthly_revenue_series_is_chronological():
    series = portfolio_snapshot(date(2026, 9, 30))["monthly_revenue"]

    assert len(series) >= 2
    assert [point["month"] for point in series] == sorted(point["month"] for point in series)
    assert all(point["revenue"] > 0 for point in series)


def test_build_portfolio_respects_requested_size():
    assert len(build_portfolio(date(2026, 9, 30), size=3)) == 3
