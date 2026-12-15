"""Vamgar API and dashboard."""

import hashlib
from datetime import date
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from src.vamgar import storage
from src.vamgar.aggregator import aggregate_offers
from src.vamgar.auth import require_api_key
from src.vamgar.cashflow import analyze_cash_gaps
from src.vamgar.demo import portfolio_snapshot
from src.vamgar.engine import score_merchant, score_merchant_from_transactions
from src.vamgar.repayment import (
    average_daily_revenue,
    build_repayment_plan,
    build_tiers,
    check_affordability,
    early_settlement_options,
    project_advance_from_request,
    resolve_provider,
)
from src.vamgar.importers import (
    CSVImportError,
    XLSXImportError,
    parse_csv_transactions,
    parse_xlsx_transactions,
)
from src.vamgar.schemas import (
    AdvanceProjection,
    AdvanceProjectionRequest,
    CashGapAnalysis,
    CreditDecision,
    CreditDecisionRecord,
    CSVImportRequest,
    MerchantSalesSummary,
    MerchantTransactionBatch,
    AggregatedCreditResponse,
    RepaymentPlanRequest,
    RepaymentPlanResponse,
    TieredPlanResponse,
    TransactionSource,
)

app = FastAPI(title="Vamgar", description="AI Merchant Credit & Working Capital Engine")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
def dashboard_redirect() -> RedirectResponse:
    """`/` is not an API route; send the browser to the dashboard instead of 404."""
    return RedirectResponse(url="/app/")


@app.get("/demo/portfolio")
def demo_portfolio(size: int = 8) -> dict:
    """داده نمایشی دترمینیستیک داشبورد — کاملاً ساختگی و بدون نیاز به API key.

    اعداد از همان موتور واقعی (cash gap + scoring + ranking) محاسبه می‌شوند،
    اما هیچ تراکنش یا تصمیمی در تاریخچه ذخیره نمی‌شود.
    """
    return portfolio_snapshot(size=max(1, min(size, 24)))


@app.post("/score", response_model=CreditDecision, dependencies=[Depends(require_api_key)])
def score(summary: MerchantSalesSummary) -> CreditDecision:
    """امتیازدهی از روی خلاصه فروش از‌قبل‌تجمیع‌شده (بدون تحلیل cash gap)."""
    decision = score_merchant(summary)
    storage.save_decision(
        decision,
        source_endpoint="/score",
        input_payload=summary.model_dump(mode="json"),
    )
    return decision


@app.post(
    "/score/transactions", response_model=CreditDecision, dependencies=[Depends(require_api_key)]
)
def score_from_transactions(batch: MerchantTransactionBatch) -> CreditDecision:
    """امتیازدهی کامل از روی تراکنش‌های خام (کارت‌خوان/PSP/مارکت‌پلیس)."""
    storage.save_transactions(batch.transactions)
    decision = score_merchant_from_transactions(batch.merchant_id, batch.transactions)
    storage.save_decision(
        decision,
        source_endpoint="/score/transactions",
        input_payload={
            "merchant_id": batch.merchant_id,
            "transaction_count": len(batch.transactions),
            "amount_sum": round(sum(tx.amount for tx in batch.transactions), 2),
            "consent": batch.consent.model_dump(mode="json") if batch.consent else None,
        },
    )
    return decision


@app.post("/aggregate/offers", response_model=AggregatedCreditResponse, dependencies=[Depends(require_api_key)])
def aggregate_credit_offers(batch: MerchantTransactionBatch) -> AggregatedCreditResponse:
    """ارزیابی مرچنت و رتبه‌بندی پیشنهادهای کاتالوگ ارائه‌دهندگان اعتبار."""
    storage.save_transactions(batch.transactions)
    decision, offers = aggregate_offers(batch.merchant_id, batch.transactions)
    storage.save_decision(
        decision,
        source_endpoint="/aggregate/offers",
        input_payload={
            "merchant_id": batch.merchant_id,
            "transaction_count": len(batch.transactions),
            "amount_sum": round(sum(tx.amount for tx in batch.transactions), 2),
            "consent": batch.consent.model_dump(mode="json") if batch.consent else None,
        },
    )
    return AggregatedCreditResponse(decision=decision, offers=offers)


@app.post("/repayment/tiers", response_model=TieredPlanResponse, dependencies=[Depends(require_api_key)])
def repayment_tiers(
    batch: MerchantTransactionBatch,
    provider_id: str | None = None,
    term_days: int = 90,
    start_date: date | None = None,
) -> TieredPlanResponse:
    """سه سطح پیشنهادی سقف اعتبار با ارزیابی توان بازپرداخت و طرح منتخب."""
    return build_tiers(
        batch,
        provider_id=provider_id,
        term_days=max(7, min(term_days, 730)),
        start_date=start_date,
    )


@app.post(
    "/repayment/plan",
    response_model=RepaymentPlanResponse,
    dependencies=[Depends(require_api_key)],
)
def repayment_plan(payload: RepaymentPlanRequest) -> RepaymentPlanResponse:
    """طرح بازپرداخت مشخص برای مبلغ و مدت درخواستی (اقساط ثابت یا درصدی از فروش)."""
    decision = score_merchant_from_transactions(payload.merchant_id, payload.transactions)
    provider = resolve_provider(decision, payload.provider_id)
    fee_rate = provider.estimated_fee_rate if provider else 0.045
    amount = payload.amount if payload.amount is not None else decision.recommended_credit_limit
    start = payload.start_date or max(tx.timestamp.date() for tx in payload.transactions)
    storage.save_decision(
        decision,
        source_endpoint="/repayment/plan",
        input_payload={
            "merchant_id": payload.merchant_id,
            "transaction_count": len(payload.transactions),
            "amount": amount,
            "term_days": payload.term_days,
        },
    )
    plan = build_repayment_plan(
        payload.merchant_id,
        amount,
        fee_rate,
        payload.term_days,
        decision.repayment_model,
        average_daily_revenue(payload.transactions),
        start,
    )
    return RepaymentPlanResponse(
        plan=plan,
        affordability=check_affordability(plan, payload.transactions),
        early_settlement=early_settlement_options(plan),
    )


@app.post(
    "/advances/project",
    response_model=AdvanceProjection,
    dependencies=[Depends(require_api_key)],
)
def project_active_advance(payload: AdvanceProjectionRequest) -> AdvanceProjection:
    """پیش‌بینی زمان اتمام یک اعتبار فعال و هشدار زودهنگام وصول."""
    return project_advance_from_request(payload)


@app.post("/cashflow/analyze", response_model=CashGapAnalysis, dependencies=[Depends(require_api_key)])
def cashflow_analyze(batch: MerchantTransactionBatch) -> CashGapAnalysis:
    """فقط تحلیل cash gap را برمی‌گرداند (برای بازبینی/دیباگ)."""
    storage.save_transactions(batch.transactions)
    return analyze_cash_gaps(batch.merchant_id, batch.transactions)


@app.post("/score/csv", response_model=CreditDecision, dependencies=[Depends(require_api_key)])
def score_from_csv(payload: CSVImportRequest) -> CreditDecision:
    """امتیازدهی کامل از روی export دوره‌ای CSV یک منبع (کارت‌خوان/PSP/مارکت‌پلیس)."""
    try:
        transactions = parse_csv_transactions(payload.csv_text, payload.merchant_id, payload.source)
    except CSVImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    storage.save_transactions(transactions)
    decision = score_merchant_from_transactions(payload.merchant_id, transactions)
    storage.save_decision(
        decision,
        source_endpoint="/score/csv",
        input_payload={
            "merchant_id": payload.merchant_id,
            "source": payload.source.value,
            "csv_sha256": storage.hash_input(payload.csv_text),
            "transaction_count": len(transactions),
        },
    )
    return decision


@app.post("/score/xlsx", response_model=CreditDecision, dependencies=[Depends(require_api_key)])
async def score_from_xlsx(
    merchant_id: str = Form(...),
    source: TransactionSource = Form(...),
    file: UploadFile = File(...),
) -> CreditDecision:
    """امتیازدهی کامل از روی export دوره‌ای xlsx یک منبع (کارت‌خوان/PSP/مارکت‌پلیس)."""
    content = await file.read()
    try:
        transactions = parse_xlsx_transactions(content, merchant_id, source)
    except XLSXImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    storage.save_transactions(transactions)
    decision = score_merchant_from_transactions(merchant_id, transactions)
    storage.save_decision(
        decision,
        source_endpoint="/score/xlsx",
        input_payload={
            "merchant_id": merchant_id,
            "source": source.value,
            "file_sha256": hashlib.sha256(content).hexdigest(),
            "transaction_count": len(transactions),
        },
    )
    return decision


@app.get(
    "/merchants/{merchant_id}/history",
    response_model=list[CreditDecisionRecord],
    dependencies=[Depends(require_api_key)],
)
def merchant_history(
    merchant_id: str,
    limit: int = Query(50, ge=1, le=500, description="تعداد رکورد (۱ تا ۵۰۰)"),
) -> list[dict]:
    """تاریخچه تصمیم‌های اعتباری ثبت‌شده یک مرچنت (جدیدترین اول)."""
    return storage.get_decision_history(merchant_id, limit)


app.mount("/app", StaticFiles(directory=Path(__file__).resolve().parents[2] / "frontend", html=True), name="dashboard")
