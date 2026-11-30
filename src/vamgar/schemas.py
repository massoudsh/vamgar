"""Pydantic schemas for merchant credit scoring requests/responses."""

from datetime import date, datetime
from enum import Enum

from pydantic import BaseModel, Field


class TransactionSource(str, Enum):
    """منبع داده تراکنش."""

    POS = "pos"
    PSP = "psp"
    MARKETPLACE = "marketplace"


class Transaction(BaseModel):
    """یک تراکنش نقدی خام مرچنت.

    amount مثبت یعنی ورود پول (فروش/تسویه) و amount منفی یعنی خروج پول
    (پرداخت به تأمین‌کننده، خرید موجودی و مانند آن).
    """

    merchant_id: str
    timestamp: datetime
    amount: float
    source: TransactionSource


class DataConsent(BaseModel):
    """ثبت حداقلی رضایت و هدف استفاده از داده تراکنش."""

    granted: bool = False
    purpose: str = "credit_assessment"
    captured_at: datetime | None = None
    source: str | None = None


class MerchantTransactionBatch(BaseModel):
    """دسته‌ای از تراکنش‌های خام یک مرچنت برای تحلیل."""

    merchant_id: str
    transactions: list[Transaction] = Field(..., min_length=1)
    consent: DataConsent | None = None


class CSVImportRequest(BaseModel):
    """ورودی import تراکنش خام از export دوره‌ای CSV یک منبع (کارت‌خوان/PSP/مارکت‌پلیس)."""

    merchant_id: str
    source: TransactionSource
    csv_text: str = Field(..., min_length=1, description="محتوای فایل CSV با هدر (ستون تاریخ + مبلغ)")


class CashGapEvent(BaseModel):
    """یک دوره پیوسته که موجودی نقدی تجمعی مرچنت منفی بوده (کسری نقدینگی)."""

    start_date: date
    end_date: date
    duration_days: int = Field(..., ge=1)
    max_deficit: float = Field(..., ge=0, description="بیشترین عمق کسری در این دوره (قدرمطلق، تومان)")


class CashGapAnalysis(BaseModel):
    """خروجی تحلیل cash gap بر پایه جریان نقدی روزانه واقعی مرچنت."""

    merchant_id: str
    period_start: date
    period_end: date
    gap_events: list[CashGapEvent]
    total_days_in_gap: int = Field(..., ge=0)
    max_gap_depth: float = Field(..., ge=0, description="بدترین (بیشترین) عمق کسری در کل بازه")
    avg_gap_depth: float = Field(..., ge=0, description="میانگین عمق کسری در دوره‌های گزارش‌شده")
    gap_frequency_per_month: float = Field(..., ge=0, description="تعداد دوره‌های کسری به ازای هر ماه")


class MerchantSalesSummary(BaseModel):
    """سیگنال تجمیع‌شده فروش مرچنت در یک بازه.

    این مدل می‌تواند دستی (برای فراخوان‌هایی که خودشان داده تجمیع‌شده
    دارند) یا به‌صورت خودکار از تراکنش‌های خام توسط
    ``vamgar.cashflow.build_sales_summary`` ساخته شود.
    """

    merchant_id: str
    monthly_revenue_avg: float = Field(..., ge=0, description="میانگین درآمد ماهانه (تومان)")
    revenue_volatility: float = Field(
        ..., ge=0, le=1, description="نوسان درآمد بین ۰ (پایدار) تا ۱ (بسیار ناپایدار)"
    )
    months_of_history: int = Field(..., ge=1, description="تعداد ماه‌هایی که داده تراکنش موجود است")


class CreditDecision(BaseModel):
    """Output of the credit scoring engine."""

    merchant_id: str
    risk_score: float = Field(..., ge=0, le=1, description="نمره ریسک؛ کمتر یعنی ریسک پایین‌تر")
    recommended_credit_limit: float = Field(..., ge=0, description="سقف اعتبار پیشنهادی (تومان)")
    repayment_model: str = Field(..., description="'fixed' یا 'revenue_share'")
    reason_codes: list[str] = Field(default_factory=list)
    review_required: bool = False
    review_reasons: list[str] = Field(default_factory=list)


class ProviderOffer(BaseModel):
    """نتیجه تطبیق تصمیم اعتباری با یک ارائه‌دهنده اعتبار."""

    provider_id: str
    provider_name: str
    eligible: bool
    offered_credit_limit: float = Field(..., ge=0)
    repayment_model: str | None = None
    fit_score: float = Field(..., ge=0, le=1)
    policy_version: str
    estimated_fee_rate: float = Field(..., ge=0, le=1)
    decision_sla_hours: int = Field(..., ge=1)
    data_requirements: list[str] = Field(default_factory=list)
    reason: str


class AggregatedCreditResponse(BaseModel):
    """تصمیم پایه و پیشنهادهای رتبه‌بندی‌شده ارائه‌دهندگان اعتبار."""

    decision: CreditDecision
    offers: list[ProviderOffer]


class CreditDecisionRecord(CreditDecision):
    """یک تصمیم اعتباری ثبت‌شده در تاریخچه، به‌همراه زمان ثبت و متادیتای audit."""

    created_at: datetime
    request_id: str | None = None
    source_endpoint: str | None = None
    input_hash: str | None = None
    engine_version: str | None = None


class PlanInstalment(BaseModel):
    """یک قسط/دوره وصول در طرح بازپرداخت."""

    due_date: date
    amount: float = Field(..., ge=0)
    cumulative: float = Field(..., ge=0)
    revenue_share_rate: float | None = Field(default=None, ge=0, le=1)


class RepaymentPlan(BaseModel):
    """طرح بازپرداخت مشخص: مبلغ، کارمزد، نرخ وصول و زمان اتمام."""

    merchant_id: str
    principal: float = Field(..., ge=0)
    repayment_model: str
    term_days: int = Field(..., ge=1)
    fee_rate: float = Field(..., ge=0)
    total_repayment: float = Field(..., ge=0)
    total_fee: float = Field(..., ge=0)
    effective_apr: float = Field(..., ge=0, description="APR تقریبی سالانه")
    holdback_rate: float | None = Field(default=None, ge=0, le=1)
    projected_completion: date
    instalments: list[PlanInstalment]


class EarlySettlementOption(BaseModel):
    """تسویه زودتر از موعد و صرفه‌جویی کارمزد پرداخت‌نشده."""

    settle_after_days: int = Field(..., ge=0)
    remaining_principal: float = Field(..., ge=0)
    unearned_fee: float = Field(..., ge=0)
    exit_discount_rate: float = Field(..., ge=0, le=1)
    settlement_amount: float = Field(..., ge=0)
    savings: float = Field(..., ge=0)


class AffordabilityCheck(BaseModel):
    """ارزیابی توان بازپرداخت و اثر طرح بر کسری نقدینگی."""

    affordable: bool
    dscr: float = Field(..., ge=0, description="پوشش خدمات بدهی؛ بالاتر بهتر")
    daily_obligation_share: float = Field(..., ge=0)
    baseline_gap_days: int = Field(..., ge=0)
    stressed_gap_days: int = Field(..., ge=0)
    extra_gap_days: int = Field(..., ge=0)
    warnings: list[str] = Field(default_factory=list)
    blocking_reasons: list[str] = Field(default_factory=list)


class OfferTier(BaseModel):
    """یکی از سطوح پیشنهادی سقف اعتبار با ارزیابی توان بازپرداخت."""

    tier: str
    principal: float = Field(..., ge=0)
    repayment_model: str
    term_days: int = Field(..., ge=1)
    fee_rate: float = Field(..., ge=0)
    total_fee: float = Field(..., ge=0)
    affordable: bool
    dscr: float = Field(..., ge=0)
    projected_completion: date
    warnings: list[str] = Field(default_factory=list)


class TieredPlanResponse(BaseModel):
    """سه سطح پیشنهادی، به‌همراه طرح کامل و تسویه زودتر از موعد سطح منتخب."""

    merchant_id: str
    recommended_tier: str = Field(..., description="conservative|recommended|stretch|none")
    base_limit: float = Field(..., ge=0)
    affordable_principal: float = Field(..., ge=0, description="بیشترین مبلغی که در این مدت قابل بازپرداخت است")
    tiers: list[OfferTier]
    plan: RepaymentPlan
    affordability: AffordabilityCheck
    early_settlement: list[EarlySettlementOption]


class RepaymentPlanRequest(MerchantTransactionBatch):
    """درخواست طرح بازپرداخت برای مبلغ و مدت مشخص."""

    amount: float | None = Field(default=None, ge=0)
    term_days: int = Field(default=90, ge=7, le=730)
    provider_id: str | None = None
    start_date: date | None = None


class AdvanceState(BaseModel):
    """وضعیت یک اعتبار فعال برای پایش وصول."""

    merchant_id: str
    principal: float = Field(..., ge=0)
    fee_rate: float = Field(default=0.0, ge=0)
    repaid_to_date: float = Field(default=0.0, ge=0)
    started_on: date
    term_days: int = Field(..., ge=1, le=1095)
    repayment_model: str = "revenue_share"
    holdback_rate: float | None = Field(default=None, ge=0, le=1)


class AdvanceProjectionRequest(MerchantTransactionBatch):
    """درخواست پیش‌بینی وضعیت یک اعتبار فعال بر اساس تراکنش‌های اخیر."""

    advance: AdvanceState
    today: date | None = None


class AdvanceProjection(BaseModel):
    """پیش‌بینی زمان اتمام اعتبار فعال و هشدارهای زودهنگام."""

    merchant_id: str
    on_track: bool
    at_risk: bool
    collected_to_date: float = Field(..., ge=0)
    outstanding: float = Field(..., ge=0)
    expected_completion: date
    projected_completion: date | None = None
    days_off_schedule: int
    recent_daily_revenue: float = Field(..., ge=0)
    baseline_daily_revenue: float = Field(..., ge=0)
    revenue_trend: float
    signals: list[str] = Field(default_factory=list)


class RepaymentPlanResponse(BaseModel):
    """طرح بازپرداخت به‌همراه ارزیابی توان بازپرداخت و گزینه‌های تسویه زودتر."""

    plan: RepaymentPlan
    affordability: AffordabilityCheck
    early_settlement: list[EarlySettlementOption]
