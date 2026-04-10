<script setup>
import { computed, ref } from 'vue'
import { Bar, Doughnut } from 'vue-chartjs'
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  BarElement,
  ArcElement,
  Tooltip,
  Legend,
} from 'chart.js'
import EquityChart from './EquityChart.vue'

ChartJS.register(CategoryScale, LinearScale, BarElement, ArcElement, Tooltip, Legend)

const props = defineProps({
  report: Object,
  reportKey: String,
  darkMode: Boolean,
})

// ── Core data ──
const trades = computed(() => props.report?.trades || [])
const pnls = computed(() => trades.value.map(t => t.pnl || 0))
const totalPnl = computed(() => pnls.value.reduce((a, b) => a + b, 0))
const wins = computed(() => pnls.value.filter(p => p > 0))
const losses = computed(() => pnls.value.filter(p => p <= 0))
const grossWin = computed(() => wins.value.reduce((a, b) => a + b, 0))
const grossLoss = computed(() => Math.abs(losses.value.reduce((a, b) => a + b, 0)))
const winRate = computed(() => trades.value.length ? (100 * wins.value.length / trades.value.length) : 0)
const profitFactor = computed(() => grossLoss.value > 0 ? (grossWin.value / grossLoss.value) : Infinity)
const avgTrade = computed(() => trades.value.length ? totalPnl.value / trades.value.length : 0)
const bestTrade = computed(() => pnls.value.length ? Math.max(...pnls.value) : 0)
const worstTrade = computed(() => pnls.value.length ? Math.min(...pnls.value) : 0)

// drawdown from report stats
const maxDD = computed(() => props.report?.stats?.max_drawdown || 0)
const maxDDPct = computed(() => props.report?.stats?.['max_drawdown_%'] || 0)

const initialBalance = computed(() => props.report?.config?.initial_balance || 10000)
const returnPct = computed(() => (totalPnl.value / initialBalance.value) * 100)

const dataSources = computed(() => {
  const ds = props.report?.data_sources
  if (!ds) return []
  return Object.entries(ds).map(([pair, src]) => ({ pair, src }))
})

// ── Stat cards ──
const statCards = computed(() => [
  { label: 'Net P&L', value: fmtUsd(totalPnl.value), sub: fmtPct(returnPct.value) + ' return', tone: totalPnl.value >= 0 ? 'green' : 'red' },
  { label: 'Trades', value: trades.value.length, sub: `${wins.value.length}W / ${losses.value.length}L`, tone: 'neutral' },
  { label: 'Win Rate', value: winRate.value.toFixed(1) + '%', sub: winRate.value >= 50 ? 'Above 50%' : 'Below 50%', tone: winRate.value >= 50 ? 'green' : 'red' },
  { label: 'Profit Factor', value: profitFactor.value === Infinity ? 'INF' : profitFactor.value.toFixed(2), sub: `${fmtUsd(grossWin.value)} / ${fmtUsd(grossLoss.value)}`, tone: profitFactor.value >= 1 ? 'green' : 'red' },
  { label: 'Avg Trade', value: fmtUsd(avgTrade.value), sub: `Best ${fmtUsd(bestTrade.value)}`, tone: avgTrade.value >= 0 ? 'green' : 'red' },
  { label: 'Max Drawdown', value: fmtUsd(maxDD.value), sub: fmtPct(maxDDPct.value), tone: 'red' },
])

function fmtUsd(v) {
  const sign = v > 0 ? '+' : v < 0 ? '-' : ''
  return sign + '$' + Math.abs(v).toFixed(2)
}
function fmtPct(v) {
  const sign = v > 0 ? '+' : ''
  return sign + v.toFixed(2) + '%'
}

// ── Per-symbol breakdown ──
const symbolStats = computed(() => {
  const map = {}
  for (const t of trades.value) {
    const key = `${t.symbol} ${t.tf}`
    if (!map[key]) map[key] = { symbol: t.symbol, tf: t.tf, trades: 0, wins: 0, pnl: 0, buys: 0, sells: 0 }
    map[key].trades++
    if ((t.pnl || 0) > 0) map[key].wins++
    map[key].pnl += (t.pnl || 0)
    if (t.dir === 'BUY') map[key].buys++
    else map[key].sells++
  }
  return Object.values(map).sort((a, b) => b.pnl - a.pnl)
})

// ── Monthly returns ──
const monthlyReturns = computed(() => {
  const map = {}
  for (const t of trades.value) {
    if (!t.exit_time) continue
    const d = new Date(t.exit_time)
    const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
    if (!map[key]) map[key] = { month: key, pnl: 0, trades: 0, wins: 0 }
    map[key].pnl += (t.pnl || 0)
    map[key].trades++
    if ((t.pnl || 0) > 0) map[key].wins++
  }
  return Object.values(map).sort((a, b) => a.month.localeCompare(b.month))
})

// ── Monthly bar chart ──
const monthlyChartData = computed(() => ({
  labels: monthlyReturns.value.map(m => m.month),
  datasets: [{
    data: monthlyReturns.value.map(m => m.pnl),
    backgroundColor: monthlyReturns.value.map(m => m.pnl >= 0 ? 'rgba(16, 185, 129, 0.7)' : 'rgba(239, 68, 68, 0.7)'),
    borderColor: monthlyReturns.value.map(m => m.pnl >= 0 ? '#10b981' : '#ef4444'),
    borderWidth: 1,
    borderRadius: 4,
  }],
}))
const monthlyChartOpts = computed(() => {
  void props.darkMode // reactive dependency for theme changes
  const style = getComputedStyle(document.documentElement)
  const bgCard = style.getPropertyValue('--bg-card').trim()
  const textMuted = style.getPropertyValue('--text-muted').trim()
  const textPrimary = style.getPropertyValue('--text-primary').trim()
  const border = style.getPropertyValue('--border').trim()
  const borderLight = style.getPropertyValue('--border-light').trim()
  return {
    animation: false,
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: bgCard,
        titleColor: textMuted,
        bodyColor: textPrimary,
        borderColor: borderLight,
        borderWidth: 1,
        padding: 10,
        bodyFont: { size: 12, family: "'JetBrains Mono', monospace" },
        callbacks: { label: (ctx) => ` P&L: $${ctx.raw.toFixed(2)}` },
      },
    },
    scales: {
      x: { ticks: { color: textMuted, font: { size: 10 } }, grid: { display: false } },
      y: {
        ticks: { color: textMuted, font: { size: 10, family: "'JetBrains Mono', monospace" }, callback: v => '$' + v },
        grid: { color: border },
      },
    },
  }
})

// ── Win/Loss donut ──
const donutData = computed(() => ({
  labels: ['Wins', 'Losses'],
  datasets: [{
    data: [wins.value.length, losses.value.length],
    backgroundColor: ['rgba(16, 185, 129, 0.8)', 'rgba(239, 68, 68, 0.8)'],
    borderColor: ['#10b981', '#ef4444'],
    borderWidth: 2,
    hoverOffset: 4,
  }],
}))
const donutOpts = computed(() => {
  void props.darkMode
  const style = getComputedStyle(document.documentElement)
  const bgCard = style.getPropertyValue('--bg-card').trim()
  const textPrimary = style.getPropertyValue('--text-primary').trim()
  const borderLight = style.getPropertyValue('--border-light').trim()
  return {
    animation: false,
    responsive: true,
    maintainAspectRatio: false,
    cutout: '68%',
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: bgCard,
        bodyColor: textPrimary,
        borderColor: borderLight,
        borderWidth: 1,
      },
    },
  }
})

// ── PnL distribution histogram ──
const pnlDistribution = computed(() => {
  if (pnls.value.length === 0) return { labels: [], data: [], colors: [] }
  const min = Math.min(...pnls.value)
  const max = Math.max(...pnls.value)
  const range = max - min || 1
  const bucketCount = 20
  const bucketSize = range / bucketCount
  const buckets = Array(bucketCount).fill(0)
  const labels = []
  for (let i = 0; i < bucketCount; i++) {
    const lo = min + i * bucketSize
    labels.push(lo.toFixed(0))
  }
  for (const p of pnls.value) {
    let idx = Math.floor((p - min) / bucketSize)
    if (idx >= bucketCount) idx = bucketCount - 1
    buckets[idx]++
  }
  const colors = labels.map(l => parseFloat(l) >= 0 ? 'rgba(16, 185, 129, 0.7)' : 'rgba(239, 68, 68, 0.7)')
  return { labels, data: buckets, colors }
})

const distChartData = computed(() => ({
  labels: pnlDistribution.value.labels,
  datasets: [{
    data: pnlDistribution.value.data,
    backgroundColor: pnlDistribution.value.colors,
    borderWidth: 0,
    borderRadius: 2,
  }],
}))
const distChartOpts = computed(() => {
  void props.darkMode
  const style = getComputedStyle(document.documentElement)
  const bgCard = style.getPropertyValue('--bg-card').trim()
  const textMuted = style.getPropertyValue('--text-muted').trim()
  const textPrimary = style.getPropertyValue('--text-primary').trim()
  const border = style.getPropertyValue('--border').trim()
  const borderLight = style.getPropertyValue('--border-light').trim()
  return {
    animation: false,
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: bgCard,
        bodyColor: textPrimary,
        borderColor: borderLight,
        borderWidth: 1,
        bodyFont: { family: "'JetBrains Mono', monospace" },
      },
    },
    scales: {
      x: { ticks: { color: textMuted, font: { size: 9 }, maxRotation: 0, maxTicksLimit: 8 }, grid: { display: false } },
      y: { ticks: { color: textMuted, font: { size: 10 } }, grid: { color: border } },
    },
  }
})

// ── Trade table ──
const filterSymbol = ref('ALL')
const filterDir = ref('ALL')
const sortField = ref('exit_time')
const sortAsc = ref(false)

const symbols = computed(() => ['ALL', ...new Set(trades.value.map(t => t.symbol))])
const directions = ['ALL', 'BUY', 'SELL']

const filteredTrades = computed(() => {
  let list = [...trades.value]
  if (filterSymbol.value !== 'ALL') list = list.filter(t => t.symbol === filterSymbol.value)
  if (filterDir.value !== 'ALL') list = list.filter(t => t.dir === filterDir.value)
  list.sort((a, b) => {
    let va = a[sortField.value], vb = b[sortField.value]
    if (typeof va === 'string') { va = va || ''; vb = vb || '' }
    if (va < vb) return sortAsc.value ? -1 : 1
    if (va > vb) return sortAsc.value ? 1 : -1
    return 0
  })
  return list
})

function toggleSort(field) {
  if (sortField.value === field) sortAsc.value = !sortAsc.value
  else { sortField.value = field; sortAsc.value = false }
}

function sortIndicator(field) {
  if (sortField.value !== field) return ''
  return sortAsc.value ? ' ^' : ' v'
}

function formatTime(t) {
  if (!t) return '-'
  return t.replace('T', ' ').substring(0, 16)
}

// ── Exit reasons breakdown ──
const exitReasons = computed(() => {
  const map = {}
  for (const t of trades.value) {
    const reason = t.reason || 'Unknown'
    // Normalize: strip the dollar amount for grouping
    const key = reason.replace(/\s*\(\$[\d.,]+\)/, '')
    if (!map[key]) map[key] = { reason: key, count: 0, pnl: 0 }
    map[key].count++
    map[key].pnl += (t.pnl || 0)
  }
  return Object.values(map).sort((a, b) => b.count - a.count)
})

// ── Config sections ──
const configOpen = ref(false)
const isRsima = computed(() => 'rsi_period' in (props.report?.config || {}))
const configSections = computed(() => {
  const c = props.report?.config
  if (!c) return []
  const strategyItems = isRsima.value
    ? pick(c, ['rsi_period','rsima_ma_period','rsima_ma_type','rsima_upper','rsima_lower'])
    : pick(c, ['macd_fast','macd_slow','macd_signal','strict_histogram','min_histogram_value'])
  const sections = [
    { title: 'Strategy', items: strategyItems },
    { title: 'Symbols', items: { trade_symbols: c.trade_symbols } },
    { title: 'Risk', items: pick(c, ['manual_lot_size','stop_loss_pct','target_profit_pct','min_distance_points','max_open_trades']) },
    { title: 'Exits', items: pick(c, ['exit_on_reverse','use_trailing','trailing_step_points']) },
  ]
  if (!isRsima.value) {
    sections.push({ title: 'Range Filter', items: pick(c, ['use_range_filter','range_mode','range_min_points','range_max_points']) })
  }
  sections.push(
    { title: 'Session', items: pick(c, ['use_session_filter','use_hour_filter','avoid_hours','use_asian_session','asian_start','asian_end','use_european_session','european_start','european_end','use_us_session','us_start','us_end']) },
    { title: 'Days', items: pick(c, ['use_day_filter','trade_monday','trade_tuesday','trade_wednesday','trade_thursday','trade_friday','trade_sunday']) },
    { title: 'Data', items: pick(c, ['data_source','start_date','end_date','initial_balance']) },
  )
  return sections
})

function pick(obj, keys) {
  const r = {}
  for (const k of keys) if (k in obj) r[k] = obj[k]
  return r
}

function fmtConfigVal(val) {
  if (Array.isArray(val)) return val.map(v => Array.isArray(v) ? v.join('/') : v).join(', ')
  if (typeof val === 'boolean') return val ? 'Yes' : 'No'
  return String(val)
}

// ── Config export: YAML ──
function configToYaml() {
  const c = props.report?.config
  if (!c) return ''
  const rsima = 'rsi_period' in c
  const header = rsima ? '# rsima_fest.yaml — RSIma Fest backtest configuration' : '# fest.yaml — MACD Fest backtest configuration'
  const lines = [header, '']
  const yamlVal = (v) => {
    if (v === null || v === undefined) return 'null'
    if (typeof v === 'boolean') return v ? 'true' : 'false'
    if (typeof v === 'string') return /[:#{}[\],&*?|>!%@`]/.test(v) ? `"${v}"` : v
    return String(v)
  }
  const strategyKeys = rsima
    ? ['rsi_period','rsima_ma_period','rsima_ma_type','rsima_upper','rsima_lower']
    : ['macd_fast','macd_slow','macd_signal','strict_histogram','min_histogram_value']
  const sections = [
    { comment: '# Strategy', keys: strategyKeys },
    { comment: '# Symbols', keys: ['trade_symbols'] },
    { comment: '# Risk', keys: ['manual_lot_size','stop_loss_pct','target_profit_pct','min_distance_points','max_open_trades'] },
    { comment: '# Exits', keys: ['exit_on_reverse','use_trailing','trailing_step_points'] },
    ...(!rsima ? [
      { comment: '# Range filter', keys: ['use_range_filter','range_mode','range_min_points','range_max_points'] },
      { comment: '# Entry', keys: ['min_histogram_value'] },
    ] : []),
    { comment: '# Session filter', keys: ['use_session_filter','use_hour_filter','avoid_hours','use_asian_session','asian_start','asian_end','use_european_session','european_start','european_end','use_us_session','us_start','us_end'] },
    { comment: '# Day filter', keys: ['use_day_filter','trade_monday','trade_tuesday','trade_wednesday','trade_thursday','trade_friday','trade_sunday'] },
    { comment: '# Backtest', keys: ['data_source','start_date','end_date','initial_balance'] },
  ]
  const written = new Set()
  for (const sec of sections) {
    lines.push(sec.comment)
    for (const k of sec.keys) {
      if (written.has(k) || !(k in c)) continue
      written.add(k)
      if (k === 'trade_symbols' && Array.isArray(c[k])) {
        lines.push('trade_symbols:')
        for (const pair of c[k]) {
          const items = Array.isArray(pair) ? pair : [pair]
          lines.push(`  - [${items.join(', ')}]`)
        }
      } else if (k === 'avoid_hours' && Array.isArray(c[k])) {
        lines.push(`avoid_hours: [${c[k].join(', ')}]`)
      } else if (k === 'avoid_hours' && (c[k] === null || c[k] === undefined || c[k] === '')) {
        lines.push('avoid_hours:')
      } else {
        lines.push(`${k}: ${yamlVal(c[k])}`)
      }
    }
    lines.push('')
  }
  return lines.join('\n')
}

// ── Config export: MT5 .set format ──
// Maps Python config keys → MQ5 input parameter names
const PY_TO_MQ5 = {
  trade_symbols: { name: 'TradeSymbols', type: 'string', transform: (v) => Array.isArray(v) ? v.map(p => Array.isArray(p) ? p.join('-') : p).join(',') : String(v) },
  // MACD strategy
  macd_fast: { name: 'MACD_Fast', type: 'int' },
  macd_slow: { name: 'MACD_Slow', type: 'int' },
  macd_signal: { name: 'MACD_Signal', type: 'int' },
  strict_histogram: { name: 'StrictHistogram', type: 'bool' },
  use_range_filter: { name: 'UseRangeFilter', type: 'bool' },
  range_mode: { name: 'RangeMode', type: 'enum', transform: (v) => v === 'MACD' ? '1' : '0' },
  range_min_points: { name: 'RangeMinPoints', type: 'int' },
  range_max_points: { name: 'RangeMaxPoints', type: 'int' },
  min_histogram_value: { name: 'MinHistogramValue', type: 'double' },
  // RSIma strategy
  rsi_period: { name: 'RSI_Period', type: 'int' },
  rsima_ma_period: { name: 'RSIma_MA_Period', type: 'int' },
  rsima_ma_type: { name: 'RSIma_MA_Type', type: 'string' },
  rsima_upper: { name: 'RSIma_Upper', type: 'double' },
  rsima_lower: { name: 'RSIma_Lower', type: 'double' },
  // Shared
  max_open_trades: { name: 'MaxOpenTrades', type: 'int' },
  manual_lot_size: { name: 'ManualLotSize', type: 'double' },
  stop_loss_pct: { name: 'StopLossPct', type: 'double' },
  target_profit_pct: { name: 'TargetProfitPct', type: 'double' },
  min_distance_points: { name: 'MinDistancePoints', type: 'int' },
  exit_on_reverse: { name: 'ExitOnReverse', type: 'bool' },
  use_trailing: { name: 'UseTrailing', type: 'bool' },
  trailing_step_points: { name: 'TrailingStepPoints', type: 'int' },
  use_session_filter: { name: 'UseSessionFilter', type: 'bool' },
  use_hour_filter: { name: 'UseHourFilter', type: 'bool' },
  avoid_hours: { name: 'AvoidHours', type: 'string', transform: (v) => Array.isArray(v) ? v.join(',') : (v || '') },
  use_asian_session: { name: 'UseAsianSession', type: 'bool' },
  asian_start: { name: 'AsianStart', type: 'int' },
  asian_end: { name: 'AsianEnd', type: 'int' },
  use_european_session: { name: 'UseEuropeanSession', type: 'bool' },
  european_start: { name: 'EuropeanStart', type: 'int' },
  european_end: { name: 'EuropeanEnd', type: 'int' },
  use_us_session: { name: 'UseUSSession', type: 'bool' },
  us_start: { name: 'USStart', type: 'int' },
  us_end: { name: 'USEnd', type: 'int' },
  use_day_filter: { name: 'UseDayFilter', type: 'bool' },
  trade_monday: { name: 'TradeMonday', type: 'bool' },
  trade_tuesday: { name: 'TradeTuesday', type: 'bool' },
  trade_wednesday: { name: 'TradeWednesday', type: 'bool' },
  trade_thursday: { name: 'TradeThursday', type: 'bool' },
  trade_friday: { name: 'TradeFriday', type: 'bool' },
  trade_sunday: { name: 'TradeSunday', type: 'bool' },
}

function configToSet() {
  const c = props.report?.config
  if (!c) return ''
  const rsima = 'rsi_period' in c
  const eaName = rsima ? 'RSIma Fest' : 'MACD Fest'
  const lines = [`; ${eaName} EA configuration`, '; Generated from backtest report', '']
  // Add MagicNumber default
  lines.push('MagicNumber=123457')
  for (const [pyKey, spec] of Object.entries(PY_TO_MQ5)) {
    if (!(pyKey in c)) continue
    let val = c[pyKey]
    if (spec.transform) val = spec.transform(val)
    else if (spec.type === 'bool') val = val ? 'true' : 'false'
    else if (spec.type === 'string') val = String(val)
    else val = String(val)
    lines.push(`${spec.name}=${val}`)
  }
  // Dashboard defaults
  lines.push('')
  lines.push('; Dashboard')
  lines.push('ShowDashboard=true')
  lines.push('MarketOpenDelayMinutes=3')
  lines.push('')
  return lines.join('\n')
}

// ── Copy / Download actions ──
const copyFeedback = ref('')

async function copyToClipboard(format) {
  const text = format === 'yaml' ? configToYaml() : configToSet()
  await navigator.clipboard.writeText(text)
  copyFeedback.value = format
  setTimeout(() => { copyFeedback.value = '' }, 2000)
}

function downloadFile(format) {
  const text = format === 'yaml' ? configToYaml() : configToSet()
  const ext = format === 'yaml' ? 'yaml' : 'set'
  const filename = format === 'yaml' ? 'fest_config.yaml' : 'macd_fest.set'
  const blob = new Blob([text], { type: 'text/plain' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}
</script>

<template>
  <div class="report">
    <!-- Header -->
    <header class="report-header">
      <div>
        <h1>Backtest Report</h1>
        <div class="report-meta">
          <span class="meta-tag" v-for="ds in dataSources" :key="ds.pair">{{ ds.pair }}: {{ ds.src }}</span>
          <span class="meta-date" v-if="report?.config?.start_date">{{ report.config.start_date }} to {{ report.config.end_date }}</span>
        </div>
      </div>
      <div class="header-pnl" :class="totalPnl >= 0 ? 'tone-green' : 'tone-red'">
        {{ fmtUsd(totalPnl) }}
      </div>
    </header>

    <!-- Stat Cards -->
    <section class="stat-cards">
      <div v-for="s in statCards" :key="s.label" class="stat-card" :class="'tone-' + s.tone">
        <div class="stat-label">{{ s.label }}</div>
        <div class="stat-value">{{ s.value }}</div>
        <div class="stat-sub">{{ s.sub }}</div>
      </div>
    </section>

    <!-- Equity Chart -->
    <section v-if="report?.equity" class="section">
      <h2>Equity Curve</h2>
      <EquityChart :equity="report.equity" :chartKey="reportKey" :initialBalance="initialBalance" :darkMode="darkMode" />
    </section>

    <!-- Charts Row: Monthly + Donut + Distribution -->
    <section class="charts-row">
      <div class="chart-panel wide">
        <h2>Monthly P&L</h2>
        <div class="chart-box">
          <Bar :data="monthlyChartData" :options="monthlyChartOpts" />
        </div>
      </div>
      <div class="chart-panel narrow">
        <h2>Win / Loss</h2>
        <div class="donut-box">
          <Doughnut :data="donutData" :options="donutOpts" />
          <div class="donut-center">
            <span class="donut-pct">{{ winRate.toFixed(0) }}%</span>
            <span class="donut-label">win rate</span>
          </div>
        </div>
      </div>
    </section>

    <section class="section">
      <h2>P&L Distribution</h2>
      <div class="chart-box-sm">
        <Bar :data="distChartData" :options="distChartOpts" />
      </div>
    </section>

    <!-- Per-Symbol Breakdown -->
    <section class="section">
      <h2>Per-Symbol Breakdown</h2>
      <div class="table-wrap compact">
        <table>
          <thead>
            <tr>
              <th>Symbol</th><th>TF</th><th>Trades</th><th>Buys</th><th>Sells</th>
              <th>Wins</th><th>Win Rate</th><th>P&L</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="s in symbolStats" :key="s.symbol + s.tf">
              <td class="cell-symbol">{{ s.symbol }}</td>
              <td>{{ s.tf }}</td>
              <td>{{ s.trades }}</td>
              <td>{{ s.buys }}</td>
              <td>{{ s.sells }}</td>
              <td>{{ s.wins }}</td>
              <td :class="(s.wins/s.trades*100) >= 50 ? 'c-green' : 'c-red'">
                {{ (s.wins / s.trades * 100).toFixed(1) }}%
              </td>
              <td :class="s.pnl >= 0 ? 'c-green' : 'c-red'" class="cell-mono">
                {{ fmtUsd(s.pnl) }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- Exit Reasons -->
    <section class="section">
      <h2>Exit Reasons</h2>
      <div class="reason-grid">
        <div v-for="r in exitReasons" :key="r.reason" class="reason-card">
          <div class="reason-name">{{ r.reason }}</div>
          <div class="reason-stats">
            <span class="reason-count">{{ r.count }} trades</span>
            <span :class="r.pnl >= 0 ? 'c-green' : 'c-red'" class="cell-mono">{{ fmtUsd(r.pnl) }}</span>
          </div>
          <div class="reason-bar-track">
            <div
              class="reason-bar-fill"
              :class="r.pnl >= 0 ? 'fill-green' : 'fill-red'"
              :style="{ width: Math.min(100, r.count / trades.length * 100) + '%' }"
            ></div>
          </div>
        </div>
      </div>
    </section>

    <!-- Monthly Returns Table -->
    <section class="section">
      <h2>Monthly Returns</h2>
      <div class="monthly-grid">
        <div
          v-for="m in monthlyReturns"
          :key="m.month"
          class="monthly-cell"
          :class="m.pnl >= 0 ? 'month-green' : 'month-red'"
        >
          <div class="month-label">{{ m.month }}</div>
          <div class="month-pnl">{{ fmtUsd(m.pnl) }}</div>
          <div class="month-meta">{{ m.trades }}T / {{ m.wins }}W</div>
        </div>
      </div>
    </section>

    <!-- Trade Log -->
    <section class="section">
      <h2>Trade Log</h2>
      <div class="table-controls">
        <div class="filter-group">
          <label>Symbol</label>
          <select v-model="filterSymbol">
            <option v-for="s in symbols" :key="s" :value="s">{{ s }}</option>
          </select>
        </div>
        <div class="filter-group">
          <label>Direction</label>
          <select v-model="filterDir">
            <option v-for="d in directions" :key="d" :value="d">{{ d }}</option>
          </select>
        </div>
        <div class="trade-count">{{ filteredTrades.length }} of {{ trades.length }} trades</div>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th @click="toggleSort('symbol')" class="sortable">Symbol{{ sortIndicator('symbol') }}</th>
              <th @click="toggleSort('tf')" class="sortable">TF{{ sortIndicator('tf') }}</th>
              <th @click="toggleSort('dir')" class="sortable">Dir{{ sortIndicator('dir') }}</th>
              <th>Lots</th>
              <th @click="toggleSort('entry_time')" class="sortable">Entry{{ sortIndicator('entry_time') }}</th>
              <th>Entry Px</th>
              <th @click="toggleSort('exit_time')" class="sortable">Exit{{ sortIndicator('exit_time') }}</th>
              <th>Exit Px</th>
              <th @click="toggleSort('pnl')" class="sortable">P&L{{ sortIndicator('pnl') }}</th>
              <th>Reason</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(t, i) in filteredTrades" :key="i">
              <td class="cell-symbol">{{ t.symbol }}</td>
              <td>{{ t.tf }}</td>
              <td>
                <span class="dir-badge" :class="t.dir === 'BUY' ? 'dir-buy' : 'dir-sell'">{{ t.dir }}</span>
              </td>
              <td class="cell-mono">{{ t.lots }}</td>
              <td class="cell-mono cell-time">{{ formatTime(t.entry_time) }}</td>
              <td class="cell-mono">{{ t.entry_price }}</td>
              <td class="cell-mono cell-time">{{ formatTime(t.exit_time) }}</td>
              <td class="cell-mono">{{ t.exit_price }}</td>
              <td :class="(t.pnl || 0) >= 0 ? 'c-green' : 'c-red'" class="cell-mono cell-pnl">
                {{ (t.pnl || 0) >= 0 ? '+' : '' }}{{ (t.pnl || 0).toFixed(2) }}
              </td>
              <td class="cell-reason">{{ t.reason }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- Config -->
    <section class="section">
      <div class="config-header">
        <h2 class="config-toggle" @click="configOpen = !configOpen">
          Configuration
          <svg :class="{ rotated: configOpen }" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M6 9l6 6 6-6"/></svg>
        </h2>
        <div v-if="configOpen" class="config-actions">
          <div class="action-group">
            <span class="action-label">Copy</span>
            <button class="action-btn" @click="copyToClipboard('yaml')" :class="{ 'btn-success': copyFeedback === 'yaml' }">
              {{ copyFeedback === 'yaml' ? 'Copied!' : 'YAML' }}
            </button>
            <button class="action-btn" @click="copyToClipboard('set')" :class="{ 'btn-success': copyFeedback === 'set' }">
              {{ copyFeedback === 'set' ? 'Copied!' : 'SET' }}
            </button>
          </div>
          <div class="action-group">
            <span class="action-label">Export</span>
            <button class="action-btn" @click="downloadFile('yaml')">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4M7 10l5 5 5-5M12 15V3"/></svg>
              YAML
            </button>
            <button class="action-btn" @click="downloadFile('set')">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4M7 10l5 5 5-5M12 15V3"/></svg>
              SET
            </button>
          </div>
        </div>
      </div>
      <div v-if="configOpen" class="config-sections">
        <div v-for="sec in configSections" :key="sec.title" class="config-block">
          <h3>{{ sec.title }}</h3>
          <div class="config-pairs">
            <template v-for="(val, key) in sec.items" :key="key">
              <span class="config-key">{{ key }}</span>
              <span class="config-val" :class="{ 'val-bool-yes': val === true, 'val-bool-no': val === false }">
                {{ fmtConfigVal(val) }}
              </span>
            </template>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.report {
  max-width: 1200px;
  margin: 0 auto;
}

/* ── Header ── */
.report-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 24px;
  padding-bottom: 20px;
  border-bottom: 1px solid var(--border);
}
h1 {
  font-size: 22px;
  font-weight: 700;
  letter-spacing: -0.5px;
}
.report-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}
.meta-tag {
  font-size: 11px;
  background: var(--bg-card);
  border: 1px solid var(--border);
  padding: 2px 8px;
  border-radius: 4px;
  color: var(--text-muted);
  font-family: 'JetBrains Mono', monospace;
}
.meta-date {
  font-size: 11px;
  color: var(--text-muted);
  padding: 2px 8px;
}
.header-pnl {
  font-size: 28px;
  font-weight: 700;
  font-family: 'JetBrains Mono', monospace;
  letter-spacing: -1px;
}
.header-pnl.tone-green { color: var(--green); }
.header-pnl.tone-red { color: var(--red); }

/* ── Stat Cards ── */
.stat-cards {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(170px, 1fr));
  gap: 12px;
  margin-bottom: 28px;
}
.stat-card {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 16px;
  transition: border-color 0.2s;
}
.stat-card:hover { border-color: var(--border-light); }
.stat-card.tone-green { border-left: 3px solid var(--green); }
.stat-card.tone-red { border-left: 3px solid var(--red); }
.stat-card.tone-neutral { border-left: 3px solid var(--accent); }
.stat-label {
  font-size: 11px;
  color: var(--text-muted);
  text-transform: uppercase;
  letter-spacing: 0.5px;
  font-weight: 500;
}
.stat-value {
  font-size: 20px;
  font-weight: 700;
  margin-top: 4px;
  font-family: 'JetBrains Mono', monospace;
  letter-spacing: -0.5px;
}
.tone-green .stat-value { color: var(--green); }
.tone-red .stat-value { color: var(--red); }
.tone-neutral .stat-value { color: var(--text-primary); }
.stat-sub {
  font-size: 11px;
  color: var(--text-muted);
  margin-top: 2px;
}

/* ── Sections ── */
.section {
  margin-bottom: 28px;
}
h2 {
  font-size: 15px;
  font-weight: 600;
  color: var(--text-secondary);
  margin-bottom: 12px;
  text-transform: uppercase;
  letter-spacing: 0.5px;
}

/* ── Charts ── */
.charts-row {
  display: grid;
  grid-template-columns: 2fr 1fr;
  gap: 16px;
  margin-bottom: 28px;
}
@media (max-width: 800px) {
  .charts-row { grid-template-columns: 1fr; }
}
.chart-panel {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 16px;
}
.chart-panel h2 { margin-bottom: 8px; }
.chart-box { height: 240px; }
.chart-box-sm {
  height: 200px;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 16px;
}

.donut-box {
  height: 200px;
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
}
.donut-center {
  position: absolute;
  display: flex;
  flex-direction: column;
  align-items: center;
}
.donut-pct {
  font-size: 24px;
  font-weight: 700;
  font-family: 'JetBrains Mono', monospace;
  color: var(--text-primary);
}
.donut-label {
  font-size: 10px;
  color: var(--text-muted);
  text-transform: uppercase;
  letter-spacing: 0.5px;
}

/* ── Tables ── */
.table-wrap {
  max-height: 500px;
  overflow: auto;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: 10px;
}
.table-wrap::-webkit-scrollbar { width: 6px; height: 6px; }
.table-wrap::-webkit-scrollbar-track { background: transparent; }
.table-wrap::-webkit-scrollbar-thumb { background: var(--border); border-radius: 3px; }

.table-wrap.compact { max-height: none; }

table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
th {
  background: var(--bg-secondary);
  padding: 10px 12px;
  text-align: left;
  position: sticky;
  top: 0;
  z-index: 1;
  font-size: 10px;
  text-transform: uppercase;
  letter-spacing: 0.5px;
  color: var(--text-muted);
  font-weight: 600;
  white-space: nowrap;
  border-bottom: 1px solid var(--border);
}
th.sortable {
  cursor: pointer;
  user-select: none;
}
th.sortable:hover { color: var(--text-secondary); }
td {
  padding: 8px 12px;
  border-bottom: 1px solid var(--border);
  white-space: nowrap;
}
tr:hover td { background: var(--bg-card-hover); }
tr:last-child td { border-bottom: none; }

.cell-symbol { font-weight: 600; color: var(--text-primary); }
.cell-mono { font-family: 'JetBrains Mono', monospace; font-size: 11px; }
.cell-time { color: var(--text-muted); font-size: 11px; }
.cell-pnl { font-weight: 600; }
.cell-reason { font-size: 11px; color: var(--text-muted); max-width: 150px; overflow: hidden; text-overflow: ellipsis; }

.c-green { color: var(--green); }
.c-red { color: var(--red); }

.dir-badge {
  font-size: 10px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 4px;
  letter-spacing: 0.3px;
}
.dir-buy { background: var(--green-soft); color: var(--green); }
.dir-sell { background: var(--red-soft); color: var(--red); }

/* ── Table controls ── */
.table-controls {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 8px;
  flex-wrap: wrap;
}
.filter-group {
  display: flex;
  align-items: center;
  gap: 6px;
}
.filter-group label {
  font-size: 11px;
  color: var(--text-muted);
  font-weight: 500;
}
.filter-group select {
  background: var(--bg-card);
  color: var(--text-primary);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 5px 8px;
  font-size: 12px;
  font-family: 'JetBrains Mono', monospace;
  cursor: pointer;
  outline: none;
}
.filter-group select:focus { border-color: var(--accent); }
.trade-count {
  margin-left: auto;
  font-size: 11px;
  color: var(--text-muted);
}

/* ── Exit Reasons ── */
.reason-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 10px;
}
.reason-card {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px 14px;
}
.reason-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
  margin-bottom: 4px;
}
.reason-stats {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
}
.reason-count { color: var(--text-muted); }
.reason-bar-track {
  height: 3px;
  background: var(--border);
  border-radius: 2px;
  margin-top: 8px;
  overflow: hidden;
}
.reason-bar-fill {
  height: 100%;
  border-radius: 2px;
  transition: width 0.3s;
}
.fill-green { background: var(--green); }
.fill-red { background: var(--red); }

/* ── Monthly grid ── */
.monthly-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  gap: 8px;
}
.monthly-cell {
  border-radius: 8px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  transition: transform 0.15s;
}
.monthly-cell:hover { transform: translateY(-1px); }
.month-green { background: var(--green-soft); border-color: rgba(16, 185, 129, 0.2); }
.month-red { background: var(--red-soft); border-color: rgba(239, 68, 68, 0.2); }
.month-label {
  font-size: 11px;
  color: var(--text-muted);
  font-family: 'JetBrains Mono', monospace;
}
.month-pnl {
  font-size: 15px;
  font-weight: 700;
  font-family: 'JetBrains Mono', monospace;
  margin-top: 2px;
}
.month-green .month-pnl { color: var(--green); }
.month-red .month-pnl { color: var(--red); }
.month-meta {
  font-size: 10px;
  color: var(--text-muted);
  margin-top: 2px;
}

/* ── Config ── */
.config-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 4px;
}
.config-toggle {
  cursor: pointer;
  display: flex;
  align-items: center;
  gap: 6px;
  user-select: none;
  margin-bottom: 0;
}
.config-toggle svg {
  transition: transform 0.2s;
  color: var(--text-muted);
}
.config-toggle svg.rotated { transform: rotate(180deg); }
.config-toggle:hover { color: var(--text-primary); }

.config-actions {
  display: flex;
  align-items: center;
  gap: 16px;
}
.action-group {
  display: flex;
  align-items: center;
  gap: 4px;
}
.action-label {
  font-size: 10px;
  color: var(--text-muted);
  text-transform: uppercase;
  letter-spacing: 0.5px;
  font-weight: 500;
  margin-right: 4px;
}
.action-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  background: var(--bg-card);
  color: var(--text-secondary);
  border: 1px solid var(--border);
  border-radius: 5px;
  padding: 4px 10px;
  font-size: 11px;
  font-weight: 600;
  font-family: 'JetBrains Mono', monospace;
  cursor: pointer;
  transition: all 0.15s;
}
.action-btn:hover {
  background: var(--bg-card-hover);
  border-color: var(--border-light);
  color: var(--text-primary);
}
.action-btn.btn-success {
  background: var(--green-soft);
  border-color: var(--green);
  color: var(--green);
}

.config-sections {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 12px;
  margin-top: 12px;
}
.config-block {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px;
}
.config-block h3 {
  font-size: 12px;
  font-weight: 600;
  color: var(--accent);
  text-transform: uppercase;
  letter-spacing: 0.5px;
  margin-bottom: 8px;
  padding-bottom: 6px;
  border-bottom: 1px solid var(--border);
}
.config-pairs {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 2px 12px;
  font-size: 12px;
}
.config-key {
  color: var(--text-muted);
  padding: 3px 0;
  font-family: 'JetBrains Mono', monospace;
  font-size: 11px;
}
.config-val {
  color: var(--text-primary);
  padding: 3px 0;
  font-family: 'JetBrains Mono', monospace;
  font-size: 11px;
}
.val-bool-yes { color: var(--green); }
.val-bool-no { color: var(--text-muted); opacity: 0.5; }
</style>
