<script setup>
import { computed } from 'vue'

const props = defineProps({
  reports: Object,
  selected: String,
  darkMode: Boolean,
})
const emit = defineEmits(['select', 'refresh', 'toggle', 'toggleTheme'])

const entries = computed(() => {
  return Object.entries(props.reports).map(([key, r]) => {
    const trades = r.trades || []
    const pnl = trades.reduce((s, t) => s + (t.pnl || 0), 0)
    const wins = trades.filter(t => (t.pnl || 0) > 0).length
    const winRate = trades.length ? (100 * wins / trades.length) : 0
    const label = key.replace(/_/g, ' ').replace(
      /(\d{4})(\d{2})(\d{2})\s(\d{2})(\d{2})(\d{2})/,
      '$1-$2-$3 $4:$5:$6'
    )
    const symbols = [...new Set(trades.map(t => t.symbol))].join(', ')
    const initBal = r.config?.initial_balance || 10000
    const roi = (pnl / initBal) * 100
    return { key, label, tradeCount: trades.length, pnl, winRate, symbols, roi }
  })
})

function fmtPnl(val) {
  const sign = val >= 0 ? '+' : ''
  return sign + val.toFixed(2)
}
</script>

<template>
  <aside class="sidebar">
    <div class="sidebar-header">
      <div class="brand">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--accent)" stroke-width="2"><path d="M3 3v18h18"/><path d="M7 16l4-8 4 4 4-8"/></svg>
        <span class="brand-text">Backtest Viewer</span>
      </div>
      <div class="header-actions">
        <button class="icon-btn" @click="emit('toggleTheme')" :title="darkMode ? 'Switch to light mode' : 'Switch to dark mode'">
          <svg v-if="darkMode" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/></svg>
          <svg v-else width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12.79A9 9 0 1111.21 3 7 7 0 0021 12.79z"/></svg>
        </button>
        <button class="icon-btn" @click="emit('toggle')" title="Close sidebar">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg>
        </button>
      </div>
    </div>

    <button class="refresh-btn" @click="emit('refresh')">
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M1 4v6h6M23 20v-6h-6"/><path d="M20.49 9A9 9 0 005.64 5.64L1 10m22 4l-4.64 4.36A9 9 0 013.51 15"/></svg>
      Refresh
    </button>

    <div class="report-list">
      <div
        v-for="entry in entries"
        :key="entry.key"
        class="report-item"
        :class="{ active: entry.key === selected }"
        @click="emit('select', entry.key)"
      >
        <div class="report-top">
          <span class="report-ts">{{ entry.label }}</span>
          <span class="pnl-badge" :class="entry.pnl >= 0 ? 'badge-green' : 'badge-red'">
            {{ fmtPnl(entry.pnl) }}
          </span>
        </div>
        <div class="report-meta">
          <span>{{ entry.tradeCount }} trades</span>
          <span class="dot">-</span>
          <span>{{ entry.winRate.toFixed(0) }}% win</span>
        </div>
        <div v-if="entry.symbols" class="report-symbols">{{ entry.symbols }}</div>
        <div class="roi-bar-track" :title="'ROI: ' + entry.roi.toFixed(1) + '%'">
          <div
            class="roi-bar-fill"
            :class="entry.roi >= 0 ? 'fill-green' : 'fill-red'"
            :style="{ width: Math.min(100, Math.abs(entry.roi) / 300 * 100) + '%' }"
          ></div>
        </div>
      </div>
    </div>

    <div v-if="entries.length === 0" class="empty">No reports found</div>
  </aside>
</template>

<style scoped>
.sidebar {
  width: 280px;
  min-width: 280px;
  background: var(--bg-secondary);
  border-right: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.sidebar-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 16px 12px;
  border-bottom: 1px solid var(--border);
}

.brand {
  display: flex;
  align-items: center;
  gap: 8px;
}

.brand-text {
  font-size: 15px;
  font-weight: 700;
  letter-spacing: -0.3px;
  color: var(--text-primary);
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 4px;
}

.icon-btn {
  background: none;
  border: none;
  color: var(--text-muted);
  cursor: pointer;
  padding: 4px;
  border-radius: 4px;
  display: flex;
  align-items: center;
  transition: all 0.15s;
}
.icon-btn:hover {
  color: var(--text-primary);
  background: var(--bg-card);
}

.refresh-btn {
  display: flex;
  align-items: center;
  gap: 6px;
  background: var(--bg-card);
  color: var(--text-secondary);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 7px 12px;
  margin: 12px 12px 8px;
  cursor: pointer;
  font-size: 12px;
  font-weight: 500;
  transition: all 0.15s;
}
.refresh-btn:hover {
  background: var(--bg-card-hover);
  border-color: var(--border-light);
  color: var(--text-primary);
}

.report-list {
  flex: 1;
  overflow-y: auto;
  padding: 4px 8px 8px;
}
.report-list::-webkit-scrollbar { width: 4px; }
.report-list::-webkit-scrollbar-track { background: transparent; }
.report-list::-webkit-scrollbar-thumb { background: var(--border); border-radius: 2px; }

.report-item {
  padding: 10px 12px;
  cursor: pointer;
  border-radius: 8px;
  margin-bottom: 2px;
  transition: all 0.15s;
  border: 1px solid transparent;
}
.report-item:hover {
  background: var(--bg-card);
}
.report-item.active {
  background: var(--bg-card);
  border-color: var(--accent);
  box-shadow: 0 0 0 1px rgba(59, 130, 246, 0.1);
}

.report-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.report-ts {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-primary);
  font-family: 'JetBrains Mono', monospace;
}

.pnl-badge {
  font-size: 11px;
  font-weight: 600;
  padding: 2px 6px;
  border-radius: 4px;
  font-family: 'JetBrains Mono', monospace;
  white-space: nowrap;
}
.badge-green { background: var(--green-soft); color: var(--green); }
.badge-red { background: var(--red-soft); color: var(--red); }

.report-meta {
  font-size: 11px;
  color: var(--text-muted);
  margin-top: 4px;
  display: flex;
  align-items: center;
  gap: 4px;
}
.dot { opacity: 0.4; }

.report-symbols {
  font-size: 10px;
  color: var(--text-muted);
  margin-top: 3px;
  opacity: 0.7;
}

.roi-bar-track {
  height: 2px;
  background: var(--border);
  border-radius: 1px;
  margin-top: 6px;
  overflow: hidden;
}
.roi-bar-fill {
  height: 100%;
  border-radius: 1px;
  transition: width 0.3s ease;
}
.fill-green { background: var(--green); }
.fill-red { background: var(--red); }

.empty {
  padding: 24px 16px;
  color: var(--text-muted);
  font-size: 13px;
  text-align: center;
}
</style>
