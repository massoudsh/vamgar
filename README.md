# Vamgar (وام‌گر)

**AI Merchant Credit & Working Capital Engine**

Vamgar (از «وام‌گر») یک موتور تصمیم‌گیری اعتباری برای کسب‌وکارهای خرد ایرانی است. هدف این پروژه این است که با استفاده از داده‌های واقعیِ تراکنشی (کارت‌خوان، تسویه PSP، سفارش‌های مارکت‌پلیس) به‌جای صورت مالی رسمی یا وثیقه، به بانک‌ها، PSPها، لندتک‌ها و مارکت‌پلیس‌ها کمک کند تصمیم بگیرند:

- به این مرچنت چقدر اعتبار بدهند (سقف امن اعتبار)
- با چه مدل بازپرداختی (اقساط ثابت در برابر درصدی از فروش روزانه)
- ریسک واقعی cash gap این کسب‌وکار چقدر است

## چرا Vamgar؟

مرچنت‌های خرد فروش و تراکنش دارند، اما داده رسمی (صورت مالی، سابقه اعتباری، وثیقه) کم دارند. این حلقه باعث می‌شود یا رد شوند یا با فرایندهای سنگین (چک، ضامن) مواجه شوند. Vamgar داده‌های پراکنده تراکنشی را به یک تصویر ریسک و ظرفیت بازپرداخت تبدیل می‌کند — قبل از اینکه اعتباردهنده کور تصمیم بگیرد.

## مدل کسب‌وکار

جزئیات کامل ایده، بازار هدف، مدل درآمدی و استراتژی محصول در [`docs/business-model.md`](docs/business-model.md) آمده است.

## ساختار پروژه

```
vamgar/
├── docs/
│   └── business-model.md      # سند کامل ایده و مدل کسب‌وکار
├── src/vamgar/
│   ├── main.py                # API (FastAPI)
│   ├── schemas.py             # مدل‌های داده (تراکنش، خلاصه فروش، تحلیل cash gap، تصمیم اعتباری)
│   ├── cashflow.py            # تحلیل جریان نقدی واقعی و تشخیص cash gap از روی تراکنش خام
│   ├── engine.py              # هسته تصمیم‌گیری اعتباری (ریسک، سقف اعتبار، مدل بازپرداخت)
│   ├── importers.py           # تبدیل export دوره‌ای CSV/xlsx منابع خارجی به مدل Transaction
│   ├── storage.py             # persistence سبک (SQLite): تراکنش idempotent + تاریخچه تصمیم
│   └── auth.py                # احراز هویت ساده با API key (هدر X-API-Key)
├── tests/
│   ├── test_engine.py
│   ├── test_cashflow.py
│   ├── test_importers.py
│   ├── test_storage.py
│   ├── test_auth.py
│   └── test_api.py
├── requirements.txt
└── README.md
```

### API

همه endpointها (به‌جز `/health`) اگر `VAMGAR_API_KEYS` ست شده باشد نیاز به هدر `X-API-Key` دارند (به بخش «احراز هویت» زیر مراجعه کن).

| Endpoint | ورودی | خروجی |
|---|---|---|
| `GET /health` | — | وضعیت سرویس (بدون نیاز به API key) |
| `POST /score/transactions` | تراکنش‌های خام مرچنت (کارت‌خوان/PSP/مارکت‌پلیس) | تصمیم اعتباری کامل (پایپ‌لاین واقعی: تحلیل cash gap + خلاصه فروش) |
| `POST /score/csv` | export دوره‌ای CSV یک منبع (ستون تاریخ + مبلغ) + `merchant_id` + `source` | تصمیم اعتباری کامل، بعد از تبدیل CSV به تراکنش خام |
| `POST /score/xlsx` | فایل xlsx (multipart، فیلد `file`) + `merchant_id` + `source` | تصمیم اعتباری کامل، بعد از تبدیل xlsx به تراکنش خام |
| `POST /cashflow/analyze` | تراکنش‌های خام مرچنت | تحلیل cash gap (دوره‌ها، عمق، فراوانی) برای بازبینی |
| `POST /score` | خلاصه فروش از‌قبل‌تجمیع‌شده | تصمیم اعتباری (بدون تحلیل cash gap، برای فراخوان‌هایی که خودشان داده تجمیع‌شده دارند) |
| `GET /merchants/{merchant_id}/history` | — (query اختیاری `limit`) | تاریخچه تصمیم‌های اعتباری ثبت‌شده آن مرچنت (جدیدترین اول) |
| `POST /repayment/tiers` | تراکنش‌های خام + query اختیاری `provider_id`, `term_days`, `start_date` | سه سطح پیشنهادی + طرح منتخب + توان بازپرداخت + گزینه‌های تسویه زودتر |
| `POST /repayment/plan` | تراکنش‌های خام + `amount` (اختیاری)، `term_days` | طرح بازپرداخت مشخص + ارزیابی توان بازپرداخت + تسویه زودتر |
| `POST /advances/project` | تراکنش‌های خام + `advance` (وضعیت اعتبار فعال) | پیش‌بینی اتمام، انحراف از برنامه و سیگنال‌های هشدار |

منطق `cashflow.py` جریان نقدی روزانه واقعی مرچنت را از تراکنش‌های خام می‌سازد، موجودی تجمعی را دنبال می‌کند و هر دوره‌ای که این موجودی منفی می‌شود را به‌عنوان یک cash gap (با عمق و مدت دقیق) ثبت می‌کند. موتور امتیازدهی در `engine.py` این عمق/فراوانی را در محاسبه ریسک، سقف اعتبار پیشنهادی و انتخاب مدل بازپرداخت (ثابت در برابر درصدی از فروش) لحاظ می‌کند.

`importers.py` اولین قدم اتصال به داده واقعی است: export دوره‌ای CSV یا xlsx (فرمت رایج کارت‌خوان/PSP/مارکت‌پلیس) را به مدل `Transaction` تبدیل می‌کند. اتصال زنده به API این منابع (به‌جای export دستی) هنوز پیاده نشده — نگاه کن به Issueهای باز پروژه.

### Persistence

سرویس قبلاً کاملاً stateless بود؛ حالا `storage.py` یک لایه SQLite سبک اضافه می‌کند:
- هر تراکنش import‌شده idempotent ذخیره می‌شود (import تکراری همان داده رکورد تکراری نمی‌سازد).
- هر `CreditDecision` صادرشده در تاریخچه مرچنت ثبت می‌شود و از `GET /merchants/{merchant_id}/history` قابل بازیابی است.
- مسیر فایل دیتابیس با متغیر محیطی `VAMGAR_DB_PATH` قابل تنظیم است (پیش‌فرض: `vamgar.db` کنار پروژه).

### احراز هویت

اگر `VAMGAR_API_KEYS` (کلیدهای مجاز، جدا شده با کاما) ست شده باشد، همه endpointها (به‌جز `/health`) به هدر `X-API-Key` معتبر نیاز دارند؛ در غیر این صورت سرویس در حالت توسعه محلی بدون احراز هویت کار می‌کند. **قبل از استقرار واقعی حتماً `VAMGAR_API_KEYS` را ست کن.** این لایه فعلاً چندمستأجری کامل (محدودسازی هر کلاینت فقط به مرچنت‌های خودش) را پیاده نمی‌کند.

## اجرای محلی (بدون Docker)

از ریشه‌ی پروژه، با همان مفسری که pip در آن نصب است (فرم `python -m` جلوی خطای `command not found: pip` و ناهم‌خوانی مفسرها را می‌گیرد):

```bash
python -m venv .venv
source .venv/bin/activate        # ویندوز: .venv\Scripts\activate
python -m pip install -r requirements.txt

# حالت توسعه (auto-reload)
python -m uvicorn src.vamgar.main:app --reload --port 8000

# یا همان دستوری که container اجرا می‌کند
python -m pip install gunicorn
VAMGAR_DB_PATH=./vamgar.db \
VAMGAR_API_KEYS=dev-key \
gunicorn src.vamgar.main:app \
  --worker-class uvicorn.workers.UvicornWorker \
  --workers 1 --bind 0.0.0.0:8000
```

سپس:
- داشبورد: `http://127.0.0.1:8000/app/` (یا فقط `http://127.0.0.1:8000/` — ریشه به داشبورد ریدایرکت می‌شود)
- health: `http://127.0.0.1:8000/health`
- مستندات API: `http://127.0.0.1:8000/docs`

> `GET /` یک مسیر API نیست؛ درخواست مرورگر به `/app/` ریدایرکت می‌شود. اگر روی `/` پاسخ `{"detail":"Not Found"}` گرفتی، یعنی پروسه‌ای که در حال اجراست کد قدیمی را دارد — سرور را ری‌استارت کن.

اگر `VAMGAR_API_KEYS` را ست کنی، همه‌ی endpointها به‌جز `/health` و `/demo/portfolio` هدر `X-API-Key` می‌خواهند.

### داشبورد

رابط مدیریتی فارسی و راست‌به‌چپ از مسیر [`/app`](http://localhost:8000/app) در دسترس است. داشبورد چهار بخش دارد: «نمای کلی»، «تحلیل نقدینگی»، «تاریخچه تصمیم‌ها» و «اکوسیستم Teal» برای مقایسه پیشنهادهای providerها.

#### داده نمایشی (demo portfolio)

نمای کلی، نمودار فروش، کارت تصمیم، هشدار کسری، پوشش providerها و جدول پرتفوی همه از `GET /demo/portfolio` خوانده می‌شوند — هیچ عددی در HTML ثابت نیست. این endpoint:

- ۸ مرچنت نمونه با ۹ archetype (پایدار، در حال رشد، فصلی، پرریسک، نزولی، مارکت‌پلیس، خرد، سابقه کم) می‌سازد؛
- هر مرچنت را از همان `build_sales_summary` → `analyze_cash_gaps` → `score_merchant` عبور می‌دهد و پیشنهادهای provider را با همان منطق `/aggregate/offers` رتبه‌بندی می‌کند؛
- کاملاً دترمینیستیک است (seed از تاریخ روز)، پس اعداد بین رفرش‌ها پایدار می‌مانند؛
- بدون API key است (چون فقط داده ساختگی است) و **هیچ تراکنش یا تصمیمی در تاریخچه ذخیره نمی‌کند**.

`size` را می‌توان بین ۱ و ۲۴ تنظیم کرد. نمای «اکوسیستم Teal» از همان سری تراکنش‌های دترمینیستیک استفاده می‌کند و با انتخاب مرچنت، تطبیق providerها را برای همان نمونه دوباره اجرا می‌کند.


### طراحی رابط

`frontend/styles.css` یک سیستم توکن تک‌منبعی است (رنگ، سایه، شعاع، حرکت) و همه‌ی کلاس‌های `index.html` و `app.js` را پوشش می‌دهد. چیدمان RTL بومی است (logical properties)، حالت `prefers-reduced-motion` رعایت می‌شود و فوکوس‌رینگ مستقل دارد.

### قابلیت‌های رقابتی

- **تصمیم توضیح‌پذیر:** هر تصمیم reason code، وضعیت بازبینی انسانی و دلیل بازبینی دارد.
- **رضایت و provenance داده:** payload تراکنش می‌تواند هدف، زمان و منبع رضایت مرچنت را ثبت کند و این metadata در audit hash ذخیره می‌شود.
- **مقایسه واقعی پیشنهادها:** providerها علاوه بر سقف، مدل بازپرداخت، کارمزد تخمینی، زمان پاسخ و نیازمندی داده را نشان می‌دهند.
- **policy versioning:** هر پیشنهاد با نسخه policy خودش برمی‌گردد تا تغییرات providerها قابل ردیابی باشد.
- **مسیر review عملیاتی:** ریسک بالا یا سابقه محدود به بازبینی انسانی علامت می‌خورد و از تصمیم خودکار جدا می‌شود.

### طرح بازپرداخت، توان‌سنجی و پایش (پنج قابلیت هم‌تراز با رقبا)

الهام‌گرفته از Wayflyer / Shopify Capital (سطح‌بندی مبلغ و اقساط شفاف)، Digipay (تسویه زودتر برای فروشندگان مارکت‌پلیس) و زیرساخت‌های اعتباری API-first (پایش وصول):

1. **زمان‌بندی مشخص بازپرداخت** (`POST /repayment/plan`) — برای هر تصمیم، جدول واقعی اقساط (هفتگی) یا نرخ وصول روزانه، کارمزد کل، APR تقریبی و تاریخ اتمام محاسبه می‌شود؛ نه فقط یک عدد سقف.
2. **دروازه توان بازپرداخت (DSCR)** — پوشش خدمات بدهی بر پایه **جریان نقدی خالص** (فروش منهای پرداخت به تأمین‌کننده) سنجیده می‌شود، نه فروش ناخالص. طرح با `dscr < 1.5` یا اگر بیش از ۱۰ روز کسری جدید بسازد، مسدود می‌شود.
3. **بازپخش طرح روی تاریخ واقعی مرچنت** — شبیه‌سازی، اقساط را روی جریان نقدی روزانه واقعی اعمال می‌کند و تعداد روزهای کسری اضافه‌شده را گزارش می‌دهد.
4. **سطوح پیشنهادی (محتاطانه / پیشنهادی / حداکثری)** — سقف موتور فقط یک سقف است؛ مبلغ واقعی از جست‌وجوی بیشترین مبلغ قابل‌بازپرداخت (`affordable_principal`) مشتق می‌شود. سطح پیشنهادی طبق تعریف قابل بازپرداخت است و سطح حداکثری عمداً می‌تواند رد شود.
5. **تسویه زودتر از موعد + پایش اعتبار فعال** — صرفه‌جویی کارمزد در ۲۵٪/۵۰٪/۷۵٪ مسیر، و پیش‌بینی اتمام اعتبار فعال بر پایه فروش ۳۰ روز اخیر با هشدار `revenue_declining` و `past_term`.

نمای «طرح بازپرداخت» در داشبورد هر سه را کنار هم نشان می‌دهد: کارت‌های سه سطح، جدول اقساط، جدول تسویه زودتر و کارت پایش.


## اجرا با Docker

دو مسیر جایگزین‌اند؛ هم‌زمان اجرا نکن (هر دو پورت ۸۰۰۰ را می‌خواهند).

**الف) Compose (پیشنهادی)** — کلید را در `.env` کنار `docker-compose.yml` بگذار:

```bash
echo "VAMGAR_API_KEYS=$(openssl rand -hex 32)" > .env
docker compose up -d --build
```

**ب) `docker run` مستقیم:**

```bash
docker build -t vamgar:local .
docker run -d --name vamgar-standalone -p 8000:8000 \
  -e VAMGAR_API_KEYS=your-long-random-key \
  -v vamgar-data:/data \
  vamgar:local
```

نام container عمداً `vamgar-standalone` است تا با container ساخته‌شده توسط Compose (`vamgar-vamgar-1`) تداخل نکند.

سپس:
- داشبورد: `http://localhost:8000/app/` (یا فقط `http://localhost:8000/`)
- health: `http://localhost:8000/health`
- مستندات API: `http://localhost:8000/docs`

### خطای «container name is already in use»

```
Error response from daemon: Conflict. The container name "/vamgar" is already in use
```

این خطا یعنی یک container قدیمی با همان نام مانده (مثلاً از اجرای قبلی با `docker run --name vamgar`، یا از نسخه‌ی قدیمی `docker-compose.yml` که `container_name` داشت). Compose فقط containerهای خودش را مدیریت می‌کند و container غریبه را برنمی‌دارد. یک‌بار پاکش کن:

```bash
docker rm -f vamgar            # حذف container قدیمی (داده در volume می‌ماند)
docker compose up -d --build   # حالا بدون تعارض بالا می‌آید
```

اگر داده‌ی آن container را می‌خواهی، volume را پاک نکن؛ `docker rm -f` فقط container را حذف می‌کند. از این نسخه به بعد `container_name` در Compose تعریف نشده، پس این تعارض تکرار نمی‌شود.

نکته‌ها:
- ایمیج با Gunicorn + Uvicorn و **یک worker** اجرا می‌شود، چون SQLite فرض می‌کند فقط یک نویسنده دارد. برای scale افقی اول به PostgreSQL مهاجرت کن.
- دیتابیس روی volume `/data` است (`VAMGAR_DB_PATH=/data/vamgar.db`) و با حذف container از بین نمی‌رود.
- container با کاربر غیر-root (`uid 10001`) اجرا می‌شود و `HEALTHCHECK` روی `/health` تنظیم شده است.
- اگر `.env` نسازی، Compose به‌خاطر `${VAMGAR_API_KEYS:?...}` با خطا متوقف می‌شود — این عمدی است تا سرویس بدون احراز هویت بالا نیاید.

### بررسی سریع پس از اجرا (هر دو مسیر)

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/health          # 200
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/app/            # 200
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/demo/portfolio  # 200
curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:8000/score \
  -H 'Content-Type: application/json' \
  -d '{"merchant_id":"m","monthly_revenue_avg":10000000,"revenue_volatility":0.1,"months_of_history":6}'   # 200 یا 401 بدون کلید
```

```bash
docker compose ps          # وضعیت healthy
docker compose logs -f     # لاگ Gunicorn
docker compose down        # توقف (داده در volume می‌ماند)
docker compose down -v     # توقف + حذف داده
```

## وضعیت

🚧 هسته امتیازدهی، تحلیل cash gap واقعی، import CSV/xlsx، persistence سبک و احراز هویت پایه پیاده‌سازی و تست شده‌اند. باقی‌مانده backlog (اتصال زنده API کارت‌خوان/PSP/مارکت‌پلیس، چندمستأجری کامل) در Issueهای باز پروژه پیگیری می‌شود.
