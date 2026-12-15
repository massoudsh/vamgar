import io
from datetime import datetime

from fastapi.testclient import TestClient
from openpyxl import Workbook

from src.vamgar.main import app

client = TestClient(app)


def _xlsx_bytes(header: list[str], rows: list[list]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(header)
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_score_csv_endpoint_returns_credit_decision():
    payload = {
        "merchant_id": "m1",
        "source": "pos",
        "csv_text": (
            "date,amount\n"
            "2026-01-01T10:00:00,-1000000\n"
            "2026-01-02T10:00:00,200000\n"
            "2026-01-03T10:00:00,200000\n"
            "2026-01-04T10:00:00,800000\n"
        ),
    }

    response = client.post("/score/csv", json=payload)

    assert response.status_code == 200
    body = response.json()
    assert body["merchant_id"] == "m1"
    assert 0 <= body["risk_score"] <= 1
    assert body["recommended_credit_limit"] >= 0


def test_score_csv_endpoint_returns_400_on_malformed_csv():
    payload = {"merchant_id": "m1", "source": "pos", "csv_text": "date,total\n2026-01-01,1000\n"}

    response = client.post("/score/csv", json=payload)

    assert response.status_code == 400


def test_score_xlsx_endpoint_returns_credit_decision():
    content = _xlsx_bytes(
        ["date", "amount"],
        [
            [datetime(2026, 1, 1, 10, 0, 0), -1_000_000],
            [datetime(2026, 1, 2, 10, 0, 0), 200_000],
            [datetime(2026, 1, 3, 10, 0, 0), 200_000],
            [datetime(2026, 1, 4, 10, 0, 0), 800_000],
        ],
    )

    response = client.post(
        "/score/xlsx",
        data={"merchant_id": "m1", "source": "pos"},
        files={"file": ("statement.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["merchant_id"] == "m1"
    assert 0 <= body["risk_score"] <= 1


def test_score_xlsx_endpoint_returns_400_on_malformed_file():
    content = _xlsx_bytes(["date", "total"], [[datetime(2026, 1, 1), 1000]])

    response = client.post(
        "/score/xlsx",
        data={"merchant_id": "m1", "source": "pos"},
        files={"file": ("statement.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )

    assert response.status_code == 400


def test_merchant_history_returns_past_decisions_newest_first():
    payload = {"merchant_id": "m1", "monthly_revenue_avg": 10_000_000, "revenue_volatility": 0.1, "months_of_history": 6}
    client.post("/score", json=payload)
    client.post("/score", json=payload)

    response = client.get("/merchants/m1/history")

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 2
    assert body[0]["merchant_id"] == "m1"


def test_merchant_history_empty_for_unknown_merchant():
    response = client.get("/merchants/unknown-merchant/history")

    assert response.status_code == 200
    assert response.json() == []


def test_dashboard_is_served_as_rtl_persian_page():
    response = client.get("/app/")
    assert response.status_code == 200
    assert 'lang="fa"' in response.text and 'dir="rtl"' in response.text
    assert client.get("/app/app.js").status_code == 200
    assert client.get("/app/styles.css").status_code == 200


def test_root_redirects_to_dashboard_instead_of_404():
    """Opening the bare host in a browser must land on the UI, not {"detail":"Not Found"}."""
    response = client.get("/", follow_redirects=False)

    assert response.status_code in (307, 308)
    assert response.headers["location"] == "/app/"


def test_mount_without_trailing_slash_redirects_to_dashboard():
    response = client.get("/app", follow_redirects=False)

    assert response.status_code in (307, 308)
    assert response.headers["location"].endswith("/app/")


def test_dashboard_analysis_payload_returns_gap_events():
    transactions = [
        {"merchant_id": "m-ui", "timestamp": "2026-09-01T10:00:00", "amount": 8000000, "source": "pos"},
        {"merchant_id": "m-ui", "timestamp": "2026-09-03T10:00:00", "amount": -14000000, "source": "psp"},
        {"merchant_id": "m-ui", "timestamp": "2026-09-07T10:00:00", "amount": 9000000, "source": "pos"},
        {"merchant_id": "m-ui", "timestamp": "2026-09-12T10:00:00", "amount": 12000000, "source": "pos"},
    ]
    response = client.post("/cashflow/analyze", json={"merchant_id": "m-ui", "transactions": transactions})
    assert response.status_code == 200
    body = response.json()
    assert len(body["gap_events"]) >= 1
    assert body["max_gap_depth"] > 0


def test_aggregate_offers_returns_ranked_provider_matches():
    transactions = [
        {"merchant_id": "m-aggregate", "timestamp": "2026-09-01T10:00:00", "amount": 12000000, "source": "pos"},
        {"merchant_id": "m-aggregate", "timestamp": "2026-09-02T10:00:00", "amount": 15000000, "source": "marketplace"},
        {"merchant_id": "m-aggregate", "timestamp": "2026-09-03T10:00:00", "amount": -4000000, "source": "psp"},
    ]
    response = client.post(
        "/aggregate/offers",
        json={"merchant_id": "m-aggregate", "transactions": transactions},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["decision"]["merchant_id"] == "m-aggregate"
    assert [offer["provider_id"] for offer in body["offers"]] == [
        offer["provider_id"] for offer in sorted(
            body["offers"], key=lambda offer: (offer["eligible"], offer["fit_score"]), reverse=True
        )
    ]
    assert any(offer["eligible"] for offer in body["offers"])
    assert all("policy_version" in offer and "estimated_fee_rate" in offer for offer in body["offers"])
    assert "reason_codes" in body["decision"]


def test_demo_portfolio_endpoint_is_public_and_computed():
    response = client.get("/demo/portfolio")

    assert response.status_code == 200
    body = response.json()
    assert body["merchant_count"] == 8
    assert body["merchants"]
    assert body["monthly_revenue"]
    # Serving the demo must not persist anything into the decision history.
    assert all(
        client.get(f"/merchants/{merchant['merchant_id']}/history").json() == []
        for merchant in body["merchants"]
    )


def test_demo_portfolio_size_is_clamped():
    assert client.get("/demo/portfolio?size=0").json()["merchant_count"] == 1
    assert client.get("/demo/portfolio?size=500").json()["merchant_count"] == 24


def _demo_batch(merchant_id: str = "merchant-1042") -> dict:
    return {
        "merchant_id": merchant_id,
        "transactions": [
            {"merchant_id": merchant_id, "timestamp": "2026-09-01T10:00:00", "amount": 12_000_000, "source": "pos"},
            {"merchant_id": merchant_id, "timestamp": "2026-09-02T10:00:00", "amount": 15_000_000, "source": "marketplace"},
            {"merchant_id": merchant_id, "timestamp": "2026-09-03T10:00:00", "amount": -4_000_000, "source": "psp"},
            {"merchant_id": merchant_id, "timestamp": "2026-09-10T10:00:00", "amount": 9_000_000, "source": "pos"},
        ],
    }


def test_repayment_tiers_returns_three_ranked_tiers():
    response = client.post("/repayment/tiers", json=_demo_batch())

    assert response.status_code == 200
    body = response.json()
    assert [tier["tier"] for tier in body["tiers"]] == ["conservative", "recommended", "stretch"]
    assert body["recommended_tier"] in {"conservative", "recommended", "stretch", "none"}
    assert body["affordable_principal"] >= 0
    assert body["plan"]["total_repayment"] >= body["plan"]["principal"]
    assert len(body["early_settlement"]) == 3


def test_repayment_plan_returns_schedule_with_affordability():
    payload = {**_demo_batch(), "amount": 30_000_000, "term_days": 60}
    response = client.post("/repayment/plan", json=payload)

    assert response.status_code == 200
    body = response.json()
    assert body["plan"]["principal"] == 30_000_000
    assert body["plan"]["instalments"]
    assert body["affordability"]["affordable"] in {True, False}
    assert "dscr" in body["affordability"]


def test_repayment_plan_blocks_impossible_amount():
    payload = {**_demo_batch(), "amount": 9_000_000_000, "term_days": 7}
    body = client.post("/repayment/plan", json=payload).json()

    assert body["affordability"]["affordable"] is False
    assert body["affordability"]["blocking_reasons"]


def test_advance_projection_endpoint():
    payload = {
        **_demo_batch(),
        "advance": {
            "merchant_id": "merchant-1042",
            "principal": 40_000_000,
            "fee_rate": 0.045,
            "repaid_to_date": 10_000_000,
            "started_on": "2026-08-15",
            "term_days": 90,
            "repayment_model": "fixed",
        },
    }
    response = client.post("/advances/project", json=payload)

    assert response.status_code == 200
    body = response.json()
    assert body["outstanding"] == round(40_000_000 * 1.045 - 10_000_000, 2)
    assert isinstance(body["signals"], list)
    assert body["expected_completion"] > "2026-08-15"


def test_dashboard_exposes_repayment_plan_view():
    page = client.get("/app/").text

    for marker in ('id="view-plan"', 'id="plan-form"', 'id="plan-tiers"', 'id="plan-rows"',
                   'id="settle-rows"', 'id="monitor-signals"', 'data-view="plan"'):
        assert marker in page


def test_history_limit_rejects_values_that_bypass_the_cap():
    """SQLite treats a negative LIMIT as unlimited, so it must be rejected up front."""
    for bad in (0, -1, -99, 501):
        assert client.get(f"/merchants/anyone/history?limit={bad}").status_code == 422

    assert client.get("/merchants/anyone/history?limit=500").status_code == 200
    assert client.get("/merchants/anyone/history").status_code == 200
