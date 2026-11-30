const $ = (selector, parent = document) => parent.querySelector(selector);
const $$ = (selector, parent = document) => [...parent.querySelectorAll(selector)];
const persianDigits = value => String(value).replace(/\d/g, digit => '۰۱۲۳۴۵۶۷۸۹'[digit]);
const formatToman = value => (value >= 1000000
  ? `${persianDigits(Number((value / 1000000).toFixed(1)))} میلیون تومان`
  : `${new Intl.NumberFormat('fa-IR').format(Math.round(value))} تومان`);

function openImportModal() {
  $('#import-modal').hidden = false;
  $('input[name="merchant_id"]', $('#score-form')).focus();
}
function closeImportModal() { $('#import-modal').hidden = true; }
const VIEW_TEXT = {
  overview: ['صبح بخیر، مدیر', 'تصویر امروز کسب‌وکارهای تحت پوشش را یک‌جا ببینید.'],
  analysis: ['تحلیل نقدینگی', 'دوره‌های کسری نقدینگی را از روی تراکنش‌های خام مرچنت بررسی کنید.'],
  history: ['تاریخچه تصمیم‌ها', 'تصمیم‌های اعتباری ثبت‌شده برای هر مرچنت را مرور کنید.'],
  network: ['اکوسیستم Teal', 'یک موتور تصمیم‌گیری، چند مسیر شفاف برای تأمین اعتبار.'],
  plan: ['طرح بازپرداخت', 'اقساط، کارمزد، توان بازپرداخت و پایش وصول را پیش از اعطا ببینید.'],
};
const formatDate = value => new Intl.DateTimeFormat('fa-IR', { dateStyle: 'medium' }).format(new Date(value));
const formatDateTime = value => new Intl.DateTimeFormat('fa-IR', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value));
const formatNumber = value => new Intl.NumberFormat('fa-IR').format(value);
const formatPercent = value => persianDigits(`${(value * 100).toFixed(1)}٪`);
const formatCompactToman = value => {
  if (value >= 1000000000) return `${persianDigits((value / 1000000000).toFixed(1))} میلیارد`;
  if (value >= 1000000) return `${persianDigits(Math.round(value / 1000000))} میلیون`;
  return new Intl.NumberFormat('fa-IR').format(Math.round(value));
};
const REPAYMENT_LABEL = model => (model === 'fixed' ? 'اقساط ثابت' : 'درصدی از فروش');
const SEGMENT_LABEL = {
  stable: 'پایدار',
  growing: 'در حال رشد',
  seasonal: 'فصلی',
  stressed: 'پرریسک',
  declining: 'نزولی',
  marketplace: 'مارکت‌پلیس',
  micro: 'خرد',
  new: 'سابقه کم',
};

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function renderRevenueChart(series) {
  const chart = $('#revenue-chart');
  if (!series.length) return;
  const max = Math.max(...series.map(point => point.revenue), 1);
  const width = 600;
  const height = 220;
  const usable = height - 22;
  const step = series.length > 1 ? width / (series.length - 1) : 0;

  const points = series.map((point, index) => {
    const x = series.length === 1 ? width / 2 : index * step;
    const y = usable - (point.revenue / max) * usable + 10;
    return { x, y };
  });

  // Smooth curve through the real values (Catmull-Rom to cubic Bezier).
  let line = `M${points[0].x},${points[0].y}`;
  for (let index = 0; index < points.length - 1; index += 1) {
    const p0 = points[index - 1] || points[index];
    const p1 = points[index];
    const p2 = points[index + 1];
    const p3 = points[index + 2] || p2;
    const c1x = p1.x + (p2.x - p0.x) / 6;
    const c1y = p1.y + (p2.y - p0.y) / 6;
    const c2x = p2.x - (p3.x - p1.x) / 6;
    const c2y = p2.y - (p3.y - p1.y) / 6;
    line += ` C${c1x},${c1y} ${c2x},${c2y} ${p2.x},${p2.y}`;
  }

  $('#chart-line-path').setAttribute('d', line);
  $('#chart-area-path').setAttribute('d', `${line} L${width},${height} L0,${height} Z`);

  const dots = $('#chart-points');
  dots.replaceChildren();
  points.forEach(point => {
    const dot = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
    dot.setAttribute('cx', point.x);
    dot.setAttribute('cy', point.y);
    dot.setAttribute('r', 3.5);
    dot.setAttribute('fill', '#4ab27e');
    dots.append(dot);
  });

  const yLabels = $('#chart-y');
  yLabels.replaceChildren();
  [1, 0.75, 0.5, 0.25, 0].forEach(fraction => {
    yLabels.append(el('span', '', formatCompactToman(max * fraction)));
  });

  const xLabels = $('#chart-x');
  xLabels.replaceChildren();
  series.forEach(point => xLabels.append(el('span', '', formatMonth(point.month))));
  chart.setAttribute('aria-label', `روند فروش ماهانه از ${formatMonth(series[0].month)} تا ${formatMonth(series[series.length - 1].month)}`);
}

const PERSIAN_MONTHS = ['فروردین', 'اردیبهشت', 'خرداد', 'تیر', 'مرداد', 'شهریور', 'مهر', 'آبان', 'آذر', 'دی', 'بهمن', 'اسفند'];

function formatMonth(key) {
  const [year, month] = key.split('-').map(Number);
  return `${PERSIAN_MONTHS[month - 1]} ${persianDigits(String(year).slice(-2))}`;
}

const RISK_TONE = score => (score < 0.3 ? ['ok', 'کم‌ریسک'] : score < 0.6 ? ['warn', 'ریسک متوسط'] : ['bad', 'پرریسک']);

function renderPortfolio(portfolio) {
  $('#ov-merchants').textContent = formatNumber(portfolio.merchant_count);
  $('#ov-total-limit').textContent = formatCompactToman(portfolio.total_credit_limit);
  $('#ov-avg-risk').textContent = persianDigits(portfolio.average_risk_score.toFixed(2));
  $('#ov-review').textContent = formatNumber(portfolio.review_queue_size);

  renderRevenueChart(portfolio.monthly_revenue);
  $('#chart-period').textContent = portfolio.monthly_revenue.length
    ? `${formatMonth(portfolio.monthly_revenue[0].month)} تا ${formatMonth(portfolio.monthly_revenue.at(-1).month)}`
    : '—';

  // Highest-risk merchant drives the decision panel — that is the interesting case.
  const flagged = portfolio.merchants.at(-1);
  if (flagged) {
    const [tone, label] = RISK_TONE(flagged.risk_score);
    const badge = $('#merchant-badge');
    badge.className = `badge ${tone}`;
    badge.textContent = flagged.review_required ? 'نیازمند بازبینی' : label;
    $('#merchant-name').textContent = flagged.name;
    $('#merchant-id').textContent = flagged.merchant_id;
    $('#merchant-avatar').textContent = flagged.name.trim()[0];
    $('#merchant-segment').textContent = SEGMENT_LABEL[flagged.segment] || flagged.segment;
    $('#risk-score').textContent = persianDigits(flagged.risk_score.toFixed(2));
    $('#credit-limit').textContent = formatToman(flagged.credit_limit);
    $('#repayment-model').textContent = REPAYMENT_LABEL(flagged.repayment_model);
    $('#best-provider').textContent = flagged.best_offer
      ? `${flagged.best_offer.provider_name} (${formatToman(flagged.best_offer.offered_credit_limit)})`
      : 'بدون پیشنهاد';
    $('#score-ring').style.background =
      `radial-gradient(closest-side,#fff 74%,transparent 75% 100%),conic-gradient(${
        flagged.risk_score < 0.3 ? 'var(--mint-strong)' : flagged.risk_score < 0.6 ? '#d6a334' : 'var(--danger)'
      } ${Math.round(flagged.risk_score * 100)}%,#e9f0ec 0)`;

    const insight = $('#decision-insight');
    insight.replaceChildren();
    insight.append(el('strong', '', flagged.review_required ? 'نیازمند بازبینی انسانی. ' : 'تصمیم خودکار است. '));
    insight.append(document.createTextNode(
      flagged.review_required
        ? `دلایل: ${flagged.review_reasons.join('، ')}.`
        : `${formatNumber(flagged.gap_events)} دوره کسری، ${formatNumber(flagged.total_days_in_gap)} روز در کسری، ${formatNumber(flagged.eligible_providers)} ارائه‌دهنده مناسب.`,
    ));
  }

  $('#gap-days').textContent = formatNumber(portfolio.total_days_in_gap);
  $('#gap-deepest').textContent = formatToman(portfolio.deepest_gap);
  const withGaps = portfolio.merchants.filter(merchant => merchant.gap_events > 0);
  $('#gap-merchants').textContent = `${formatNumber(withGaps.length)} از ${formatNumber(portfolio.merchant_count)}`;
  $('#gap-worst').textContent = flagged ? flagged.name : '—';

  const coverage = $('#provider-coverage');
  coverage.replaceChildren();
  portfolio.provider_coverage.forEach((provider, index) => {
    const item = document.createElement('li');
    const logo = el('span', `source-logo ${index % 2 ? 'psp' : 'pos'}`, provider.provider_name.trim()[0]);
    const body = document.createElement('div');
    body.append(el('strong', '', provider.provider_name));
    body.append(el('span', '', `${formatNumber(provider.eligible_merchants)} از ${formatNumber(portfolio.merchant_count)} مرچنت واجد شرایط`));
    const share = Math.round((provider.eligible_merchants / portfolio.merchant_count) * 100);
    item.append(logo, body, el('span', 'connected', `${persianDigits(share)}٪`));
    coverage.append(item);
  });

  const rows = $('#portfolio-rows');
  rows.replaceChildren();
  portfolio.merchants.forEach(merchant => {
    const row = document.createElement('tr');
    const nameCell = document.createElement('td');
    nameCell.append(el('strong', '', merchant.name));
    nameCell.append(el('span', 'muted', ` ${merchant.merchant_id}`));
    row.append(nameCell);
    addCell(row, SEGMENT_LABEL[merchant.segment] || merchant.segment);
    addCell(row, formatToman(merchant.monthly_revenue_avg));
    const riskCell = addCell(row, `${persianDigits(merchant.risk_score.toFixed(2))} `);
    const [tone, label] = RISK_TONE(merchant.risk_score);
    riskCell.append(el('span', `chip ${merchant.review_required ? 'warn' : tone}`, merchant.review_required ? 'بازبینی' : label));
    addCell(row, formatToman(merchant.credit_limit));
    addCell(row, REPAYMENT_LABEL(merchant.repayment_model));
    addCell(row, merchant.gap_events ? `${formatNumber(merchant.gap_events)} دوره / ${formatNumber(merchant.total_days_in_gap)} روز` : 'ندارد');
    addCell(row, `${formatNumber(merchant.eligible_providers)} ارائه‌دهنده`);
    rows.append(row);
  });
  $('#portfolio-empty').hidden = portfolio.merchants.length > 0;
  $('.table-wrap', rows.closest('.table-panel')).hidden = portfolio.merchants.length === 0;
}

async function loadPortfolio() {
  const rows = $('#portfolio-rows');
  try {
    const portfolio = await apiRequest('/demo/portfolio');
    demoSnapshots = portfolio;
    renderPortfolio(portfolio);
  } catch (error) {
    rows.replaceChildren();
    const message = $('#portfolio-empty');
    message.hidden = false;
    message.textContent = `داده نمایشی در دسترس نیست: ${error.message}`;
    $('.table-wrap', rows.closest('.table-panel')).hidden = true;
  }
}

$('#reload-portfolio').addEventListener('click', loadPortfolio);

function selectView(view) {
  if (view === 'import') { openImportModal(); return; }
  $$('.nav-item').forEach(item => item.classList.toggle('active', item.dataset.view === view));
  $$('.view').forEach(section => { section.hidden = section.id !== `view-${view}`; });
  const [title, subtitle] = VIEW_TEXT[view];
  $('.page-heading h1').textContent = title;
  $('.page-heading .muted').textContent = subtitle;
  if (view === 'network') loadNetworkOverview();
  if (view === 'plan') loadPlan();
}

let demoSnapshots = null;

async function apiRequest(path, { apiKey, body } = {}) {
  const headers = {};
  if (apiKey) headers['X-API-Key'] = apiKey;
  if (body) headers['Content-Type'] = 'application/json';
  const response = await fetch(path, { method: body ? 'POST' : 'GET', headers, body: body && JSON.stringify(body) });
  if (!response.ok) {
    let detail = '';
    try { detail = (await response.json()).detail; } catch { /* non-JSON error body */ }
    if (response.status === 401 || response.status === 403) detail = 'کلید API نامعتبر است.';
    else if (response.status === 422) detail = 'ساختار داده ورودی معتبر نیست.';
    throw new Error(typeof detail === 'string' && detail ? detail : 'درخواست انجام نشد.');
  }
  return response.json();
}

function setStatus(form, message, ok = false) {
  const status = $('.form-status', form);
  status.style.color = ok ? '#3a9d73' : '#d66355';
  status.textContent = message;
}

async function withSubmitState(form, label, task) {
  const submit = $('button[type="submit"]', form);
  const original = submit.textContent;
  submit.disabled = true;
  submit.textContent = label;
  setStatus(form, '');
  try { await task(); } catch (error) { setStatus(form, error.message); } finally { submit.disabled = false; submit.textContent = original; }
}

function addCell(row, text) { const cell = document.createElement('td'); cell.textContent = text; row.append(cell); return cell; }

const DEMO_TRANSACTIONS = [
  { timestamp: '2026-09-01T10:00:00', amount: 12000000, source: 'pos' },
  { timestamp: '2026-09-02T10:00:00', amount: 15000000, source: 'marketplace' },
  { timestamp: '2026-09-03T10:00:00', amount: -4000000, source: 'psp' },
];

function demoMerchantOptions() {
  return (demoSnapshots?.merchants || []).map(merchant => merchant.merchant_id);
}

function renderProviderCards(offers) {
  const list = $('#network-providers');
  list.replaceChildren();
  offers.forEach((offer, index) => {
    const card = document.createElement('div');
    card.className = `provider-card ${offer.eligible ? 'provider-match' : 'provider-muted'}`;
    const identity = document.createElement('div');
    identity.className = 'provider-identity';
    const rank = el('span', 'provider-rank', persianDigits(String(index + 1).padStart(2, '0')));
    const name = el('strong', '', offer.provider_name);
    identity.append(rank, name);
    const details = document.createElement('div');
    details.className = 'provider-details';
    const amount = el('strong', '', offer.eligible ? formatToman(offer.offered_credit_limit) : '—');
    const reason = el('span', '', offer.eligible
      ? `تناسب ${persianDigits(Math.round(offer.fit_score * 100))}٪ · ${REPAYMENT_LABEL(offer.repayment_model)} · کارمزد ${formatPercent(offer.estimated_fee_rate)} · پاسخ ${formatNumber(offer.decision_sla_hours)} ساعت`
      : offer.reason);
    details.append(amount, reason);
    const status = el('span', `provider-status ${offer.eligible ? 'match' : 'no-match'}`, offer.eligible ? 'مناسب' : 'نامتناسب');
    card.append(identity, details, status);
    list.append(card);
  });
}

async function loadNetworkOverview() {
  const list = $('#network-providers');
  list.replaceChildren(el('p', 'empty-state', 'در حال دریافت پیشنهادها…'));
  try {
    if (!demoSnapshots) {
      demoSnapshots = await apiRequest('/demo/portfolio');
      renderPortfolio(demoSnapshots);
    }
    const selector = $('#network-merchant');
    const merchantId = selector.value || demoSnapshots.merchants.at(-1)?.merchant_id;
    if (!selector.options.length) {
      demoSnapshots.merchants.forEach(merchant => {
        const option = document.createElement('option');
        option.value = merchant.merchant_id;
        option.textContent = `${merchant.name} — ${SEGMENT_LABEL[merchant.segment] || merchant.segment}`;
        selector.append(option);
      });
      selector.value = merchantId;
    }

    const transactions = demoTransactionsFor(merchantId);
    const result = await apiRequest('/aggregate/offers', {
      body: { merchant_id: merchantId, transactions },
    });
    const { decision, offers } = result;
    $('#network-risk').textContent = persianDigits(Number(decision.risk_score).toFixed(2));
    $('#network-limit').textContent = formatToman(decision.recommended_credit_limit);
    $('#network-repayment').textContent = REPAYMENT_LABEL(decision.repayment_model);
    $('#network-explanation').textContent = decision.review_required
      ? `نیازمند بازبینی انسانی: ${decision.review_reasons.join('، ')}`
      : `دلایل تصمیم: ${decision.reason_codes.join('، ')}`;
    $('#network-match-count').textContent = formatNumber(offers.filter(offer => offer.eligible).length);
    renderProviderCards(offers);
  } catch (error) {
    list.replaceChildren(el('p', 'empty-state', error.message));
  }
}

function demoTransactionsFor(merchantId) {
  // The API regenerates the same deterministic series, so the Teal view can
  // reuse the scored merchant instead of inventing a second dataset.
  return (demoSnapshots?.transactions?.[merchantId] || DEMO_TRANSACTIONS)
    .map(item => ({ ...item, merchant_id: merchantId }));
}

$('#network-merchant').addEventListener('change', loadNetworkOverview);

const TIER_LABEL = { conservative: 'محتاطانه', recommended: 'پیشنهادی', stretch: 'حداکثری' };

function fillMerchantSelect(select, merchants, preferredId) {
  if (select.options.length) return;
  merchants.forEach(merchant => {
    const option = document.createElement('option');
    option.value = merchant.merchant_id;
    option.textContent = `${merchant.name} — ${SEGMENT_LABEL[merchant.segment] || merchant.segment}`;
    select.append(option);
  });
  if (preferredId) select.value = preferredId;
}

function signalCards(container, entries) {
  container.replaceChildren();
  entries.forEach(([label, value]) => {
    const card = document.createElement('div');
    card.append(el('span', '', label), el('strong', '', value));
    container.append(card);
  });
}

function renderTiers(tiers, chosen) {
  const grid = $('#plan-tiers');
  grid.replaceChildren();
  tiers.forEach((tier, index) => {
    const card = document.createElement('article');
    card.className = 'metric-card';
    const head = el('div', 'metric-head');
    const title = el('span', '', `${TIER_LABEL[tier.tier] || tier.tier}${tier.tier === chosen ? ' · منتخب' : ''}`);
    const icon = el('span', `metric-icon ${['mint', 'gold', 'blue'][index % 3]}`, '₪');
    head.append(title, icon);
    const amount = el('strong', '', formatCompactToman(tier.principal));
    const badge = el('span', `chip ${tier.affordable ? 'ok' : 'bad'}`, tier.affordable ? 'قابل بازپرداخت' : 'خارج از توان');
    const meta = el('span', 'trend neutral', `DSCR ${persianDigits(tier.dscr.toFixed(2))} · کارمزد ${formatToman(tier.total_fee)}`);
    card.append(head, amount, badge, meta);
    grid.append(card);
  });
}

function renderPlan(plan, affordability) {
  const model = REPAYMENT_LABEL(plan.repayment_model);
  $('#plan-headline').textContent = `${formatToman(plan.principal)} · ${model}`;
  const badge = $('#plan-badge');
  badge.className = `badge ${affordability.affordable ? 'success' : 'bad'}`;
  badge.textContent = affordability.affordable ? 'قابل بازپرداخت' : 'نیازمند بازنگری';

  signalCards($('#plan-signals'), [
    ['کل بازپرداخت', formatToman(plan.total_repayment)],
    ['کارمزد کل', formatToman(plan.total_fee)],
    ['APR تقریبی', formatPercent(plan.effective_apr)],
    ['مدت', `${formatNumber(plan.term_days)} روز`],
    ['DSCR', persianDigits(affordability.dscr.toFixed(2))],
    ['روز کسری اضافه', formatNumber(affordability.extra_gap_days)],
  ]);

  const notes = [];
  if (plan.holdback_rate !== null && plan.holdback_rate !== undefined) {
    notes.push(`نرخ وصول: ${formatPercent(plan.holdback_rate)} از فروش روزانه`);
  }
  notes.push(`اتمام پیش‌بینی‌شده: ${formatDate(plan.projected_completion)}`);
  if (affordability.blocking_reasons.length) notes.push(`مانع: ${affordability.blocking_reasons.join('، ')}`);
  if (affordability.warnings.length) notes.push(`هشدار: ${affordability.warnings.join('، ')}`);
  $('#plan-notes').textContent = notes.join(' · ');

  const rows = $('#plan-rows');
  rows.replaceChildren();
  plan.instalments.forEach(instalment => {
    const row = document.createElement('tr');
    addCell(row, formatDate(instalment.due_date));
    addCell(row, formatToman(instalment.amount));
    addCell(row, formatToman(instalment.cumulative));
    addCell(row, instalment.revenue_share_rate ? formatPercent(instalment.revenue_share_rate) : 'قسط ثابت');
    rows.append(row);
  });
}

function renderSettlement(options, plan) {
  const rows = $('#settle-rows');
  rows.replaceChildren();
  options.forEach(option => {
    const row = document.createElement('tr');
    addCell(row, `${formatNumber(option.settle_after_days)} روز (${formatPercent(option.settle_after_days / plan.term_days)})`);
    addCell(row, formatToman(option.remaining_principal));
    addCell(row, formatToman(option.unearned_fee));
    addCell(row, formatToman(option.settlement_amount));
    const savings = addCell(row, '');
    savings.append(el('span', 'chip ok', formatToman(option.savings)));
    rows.append(row);
  });
}

function renderMonitoring(projection) {
  const badge = $('#monitor-badge');
  badge.className = `badge ${projection.at_risk ? 'bad' : 'success'}`;
  badge.textContent = projection.at_risk ? 'در معرض ریسک' : 'طبق برنامه';
  signalCards($('#monitor-signals'), [
    ['مانده', formatToman(projection.outstanding)],
    ['وصول‌شده', formatToman(projection.collected_to_date)],
    ['اتمام مورد انتظار', formatDate(projection.expected_completion)],
    ['اتمام پیش‌بینی‌شده', projection.projected_completion ? formatDate(projection.projected_completion) : '—'],
    ['انحراف', `${formatNumber(projection.days_off_schedule)} روز`],
    ['روند فروش', formatPercent(projection.revenue_trend)],
  ]);
  $('#monitor-notes').textContent = projection.signals.length
    ? `سیگنال‌ها: ${projection.signals.join('، ')}`
    : 'سیگنال نگران‌کننده‌ای دیده نشد.';
}

async function loadPlan() {
  const form = $('#plan-form');
  const select = $('#plan-merchant');
  try {
    if (!demoSnapshots) {
      demoSnapshots = await apiRequest('/demo/portfolio');
      renderPortfolio(demoSnapshots);
    }
    const merchants = demoSnapshots.merchants;
    fillMerchantSelect(select, merchants, select.value || merchants[0]?.merchant_id);
    const data = new FormData(form);
    const merchantId = select.value;
    const termDays = Number(data.get('term_days'));
    const transactions = demoTransactionsFor(merchantId);
    const apiKey = data.get('api_key');
    const amountRaw = (data.get('amount') || '').replace(/[^0-9]/g, '');

    const tiered = await apiRequest(`/repayment/tiers?term_days=${termDays}`, {
      apiKey,
      body: { merchant_id: merchantId, transactions },
    });

    let plan = tiered.plan;
    let affordability = tiered.affordability;
    let settlement = tiered.early_settlement;
    if (amountRaw) {
      const custom = await apiRequest('/repayment/plan', {
        apiKey,
        body: { merchant_id: merchantId, transactions, amount: Number(amountRaw), term_days: termDays },
      });
      plan = custom.plan;
      affordability = custom.affordability;
      settlement = custom.early_settlement;
    }

    renderTiers(tiered.tiers, tiered.recommended_tier);
    renderPlan(plan, affordability);
    renderSettlement(settlement, plan);

    const dates = transactions.map(item => item.timestamp).sort();
    const observationEnd = dates.at(-1).slice(0, 10);
    const startedOn = new Date(observationEnd);
    startedOn.setDate(startedOn.getDate() - 30);
    const advance = {
      merchant_id: merchantId,
      principal: plan.principal,
      fee_rate: plan.fee_rate,
      repaid_to_date: plan.total_repayment * 0.4,
      started_on: startedOn.toISOString().slice(0, 10),
      term_days: plan.term_days,
      repayment_model: plan.repayment_model,
      holdback_rate: plan.holdback_rate,
    };
    const projection = await apiRequest('/advances/project', {
      apiKey,
      body: { merchant_id: merchantId, transactions, advance, today: observationEnd },
    });
    renderMonitoring(projection);
    $('#plan-result').hidden = false;
    setStatus(form, tiered.recommended_tier === 'none' ? 'هیچ سطحی قابل بازپرداخت نیست؛ دلایل را ببینید.' : 'طرح محاسبه شد.', tiered.recommended_tier !== 'none');
  } catch (error) {
    setStatus(form, error.message);
  }
}

$('#plan-form').addEventListener('submit', event => {
  event.preventDefault();
  loadPlan();
});


$('#analysis-form').addEventListener('submit', event => {
  event.preventDefault();
  const form = event.currentTarget;
  const data = new FormData(form);
  const merchantId = data.get('merchant_id').trim();
  let transactions;
  try { transactions = JSON.parse(data.get('transactions')); } catch { setStatus(form, 'داده تراکنش باید JSON معتبر باشد.'); return; }
  if (!Array.isArray(transactions) || !transactions.length) { setStatus(form, 'حداقل یک تراکنش لازم است.'); return; }
  withSubmitState(form, 'در حال تحلیل…', async () => {
    const result = await apiRequest('/cashflow/analyze', {
      apiKey: data.get('api_key'),
      body: { merchant_id: merchantId, transactions: transactions.map(item => ({ ...item, merchant_id: merchantId })) },
    });
    $('#an-events').textContent = formatNumber(result.gap_events.length);
    $('#an-days').textContent = formatNumber(result.total_days_in_gap);
    $('#an-max').textContent = formatToman(result.max_gap_depth);
    $('#an-freq').textContent = formatNumber(Number(result.gap_frequency_per_month.toFixed(2)));
    const rows = $('#an-rows');
    rows.replaceChildren();
    result.gap_events.forEach(gap => {
      const row = document.createElement('tr');
      addCell(row, formatDate(gap.start_date));
      addCell(row, formatDate(gap.end_date));
      addCell(row, `${formatNumber(gap.duration_days)} روز`);
      addCell(row, formatToman(gap.max_deficit));
      rows.append(row);
    });
    $('#an-empty').hidden = result.gap_events.length > 0;
    $('.table-wrap', $('#analysis-result')).hidden = result.gap_events.length === 0;
    $('#analysis-result').hidden = false;
    setStatus(form, 'تحلیل انجام شد.', true);
  });
});

const RISK_CHIP = score => (score < 0.3 ? ['کم‌ریسک', 'ok'] : score < 0.6 ? ['ریسک متوسط', 'warn'] : ['پرریسک', 'bad']);

$('#history-form').addEventListener('submit', event => {
  event.preventDefault();
  const form = event.currentTarget;
  const data = new FormData(form);
  const merchantId = data.get('merchant_id').trim();
  withSubmitState(form, 'در حال دریافت…', async () => {
    const records = await apiRequest(`/merchants/${encodeURIComponent(merchantId)}/history`, { apiKey: data.get('api_key') });
    const rows = $('#hist-rows');
    rows.replaceChildren();
    records.forEach(record => {
      const row = document.createElement('tr');
      addCell(row, formatDateTime(record.created_at));
      const scoreCell = addCell(row, `${persianDigits(Number(record.risk_score).toFixed(2))} `);
      const [label, tone] = RISK_CHIP(record.risk_score);
      const chip = document.createElement('span');
      chip.className = `chip ${tone}`;
      chip.textContent = label;
      scoreCell.append(chip);
      addCell(row, formatToman(record.recommended_credit_limit));
      addCell(row, record.repayment_model === 'fixed' ? 'اقساط ثابت' : 'درصدی از فروش');
      rows.append(row);
    });
    $('#hist-empty').hidden = records.length > 0;
    $('.table-wrap', $('#history-result')).hidden = records.length === 0;
    $('#history-result').hidden = false;
    if (records.length) setStatus(form, `${formatNumber(records.length)} تصمیم یافت شد.`, true);
  });
});

$$('[data-view]').forEach(button => button.addEventListener('click', () => selectView(button.dataset.view)));
$$('.modal-close, .modal-cancel').forEach(button => button.addEventListener('click', closeImportModal));
$('#import-modal').addEventListener('click', event => { if (event.target === $('#import-modal')) closeImportModal(); });

document.addEventListener('keydown', event => { if (event.key === 'Escape') closeImportModal(); });

$('#score-form').addEventListener('submit', async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const formData = new FormData(form);
  const status = $('.form-status', form);
  const submit = $('button[type="submit"]', form);
  let transactions;
  try { transactions = JSON.parse(formData.get('transactions')); } catch { status.textContent = 'داده تراکنش باید JSON معتبر باشد.'; return; }
  submit.disabled = true;
  submit.textContent = 'در حال مقایسه…';
  status.textContent = '';
  try {
    const payload = await apiRequest('/aggregate/offers', {
      apiKey: formData.get('api_key'),
      body: { merchant_id: formData.get('merchant_id'), consent: { granted: formData.get('consent') === 'on', purpose: 'credit_assessment', source: 'dashboard' }, transactions: transactions.map(item => ({ ...item, merchant_id: formData.get('merchant_id') })) },
    });
    const decision = payload.decision;
    $('#merchant-id').textContent = decision.merchant_id;
    $('#risk-score').textContent = persianDigits(Number(decision.risk_score).toFixed(2));
    $('#credit-limit').textContent = formatToman(decision.recommended_credit_limit);
    $('#repayment-model').textContent = decision.repayment_model === 'fixed' ? 'اقساط ثابت' : 'درصدی از فروش';
    const offerList = $('#offer-list');
    offerList.replaceChildren();
    payload.offers.forEach(offer => {
      const item = document.createElement('div');
      item.className = `offer-row ${offer.eligible ? 'eligible' : 'ineligible'}`;
      const name = document.createElement('strong');
      name.textContent = offer.provider_name;
      const details = document.createElement('span');
      details.textContent = offer.eligible
        ? `${formatToman(offer.offered_credit_limit)} · ${offer.repayment_model === 'fixed' ? 'اقساط ثابت' : 'درصدی از فروش'} · کارمزد ${formatPercent(offer.estimated_fee_rate)} · پاسخ ${formatNumber(offer.decision_sla_hours)} ساعت`
        : offer.reason;
      item.append(name, details);
      offerList.append(item);
    });
    $('#offer-results').hidden = false;
    status.style.color = '#3a9d73';
    status.textContent = 'تصمیم با موفقیت صادر شد.';
    setTimeout(closeImportModal, 800);
  } catch (error) { status.style.color = '#d66355'; status.textContent = error.message; }
  finally { submit.disabled = false; submit.textContent = 'مقایسه پیشنهادهای اعتبار'; }
});

fetch('/health').then(response => { if (!response.ok) throw new Error(); }).catch(() => { $('.status-dot span').textContent = 'اتصال نیاز به بررسی دارد'; $('.status-dot i').style.background = '#e5ad4c'; });

loadPortfolio();
