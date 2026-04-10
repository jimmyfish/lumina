<script setup>
import { ref, onMounted } from 'vue'
import Sidebar from './components/Sidebar.vue'
import ReportDetail from './components/ReportDetail.vue'

const reports = ref({})
const selectedKey = ref(null)
const loading = ref(true)
const sidebarOpen = ref(true)
const darkMode = ref(true)

function toggleTheme() {
  darkMode.value = !darkMode.value
  document.documentElement.setAttribute('data-theme', darkMode.value ? 'dark' : 'light')
}

async function fetchReports() {
  loading.value = true
  try {
    const manifestRes = await fetch('/reports.json')
    const timestamps = await manifestRes.json()
    const all = {}
    for (const ts of timestamps) {
      const res = await fetch(`/${ts}/report.json`)
      all[ts] = await res.json()
    }
    reports.value = all
  } catch (e) {
    console.error('Failed to load reports:', e)
  }
  loading.value = false
}

onMounted(fetchReports)
</script>

<template>
  <div class="app">
    <Sidebar
      v-show="sidebarOpen"
      :reports="reports"
      :selected="selectedKey"
      :darkMode="darkMode"
      @select="selectedKey = $event"
      @refresh="fetchReports"
      @toggle="sidebarOpen = false"
      @toggleTheme="toggleTheme"
    />
    <main class="content">
      <button v-if="!sidebarOpen" class="sidebar-open-btn" @click="sidebarOpen = true">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 12h18M3 6h18M3 18h18"/></svg>
      </button>
      <div v-if="loading" class="placeholder">
        <div class="loader"></div>
        <span>Loading reports...</span>
      </div>
      <div v-else-if="!selectedKey" class="placeholder empty-state">
        <svg width="80" height="80" viewBox="0 0 24 24" fill="none" stroke="url(#emptyGrad)" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round">
          <defs>
            <linearGradient id="emptyGrad" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stop-color="var(--accent)" />
              <stop offset="100%" stop-color="var(--purple)" />
            </linearGradient>
          </defs>
          <path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z" />
          <polyline points="14 2 14 8 20 8" />
          <line x1="9" y1="13" x2="15" y2="13" />
          <line x1="9" y1="17" x2="13" y2="17" />
        </svg>
        <span class="empty-title">No report selected</span>
        <span class="empty-sub">Pick a report from the sidebar to view stats, trades, and equity curves</span>
      </div>
      <ReportDetail v-else :report="reports[selectedKey]" :reportKey="selectedKey" :darkMode="darkMode" />
    </main>
  </div>
</template>

<style>
:root {
  --bg-primary: #0b0e17;
  --bg-secondary: #111827;
  --bg-card: #1a2235;
  --bg-card-hover: #1f2a40;
  --bg-input: #0f172a;
  --border: #1e293b;
  --border-light: #334155;
  --text-primary: #f1f5f9;
  --text-secondary: #94a3b8;
  --text-muted: #64748b;
  --accent: #3b82f6;
  --accent-hover: #60a5fa;
  --green: #10b981;
  --green-soft: rgba(16, 185, 129, 0.15);
  --red: #ef4444;
  --red-soft: rgba(239, 68, 68, 0.15);
  --yellow: #f59e0b;
  --yellow-soft: rgba(245, 158, 11, 0.15);
  --purple: #8b5cf6;
  --cyan: #06b6d4;
}

[data-theme="light"] {
  --bg-primary: #f8fafc;
  --bg-secondary: #ffffff;
  --bg-card: #ffffff;
  --bg-card-hover: #f1f5f9;
  --bg-input: #f1f5f9;
  --border: #e2e8f0;
  --border-light: #cbd5e1;
  --text-primary: #0f172a;
  --text-secondary: #475569;
  --text-muted: #94a3b8;
  --accent: #3b82f6;
  --accent-hover: #2563eb;
  --green: #059669;
  --green-soft: rgba(5, 150, 105, 0.1);
  --red: #dc2626;
  --red-soft: rgba(220, 38, 38, 0.1);
  --yellow: #d97706;
  --yellow-soft: rgba(217, 119, 6, 0.1);
  --purple: #7c3aed;
  --cyan: #0891b2;
}

* { margin: 0; padding: 0; box-sizing: border-box; }

body {
  font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
  background: var(--bg-primary);
  color: var(--text-primary);
  -webkit-font-smoothing: antialiased;
}

.app {
  display: flex;
  height: 100vh;
}

.content {
  flex: 1;
  overflow-y: auto;
  padding: 28px 32px;
  background: var(--bg-primary);
}

.content::-webkit-scrollbar { width: 6px; }
.content::-webkit-scrollbar-track { background: transparent; }
.content::-webkit-scrollbar-thumb { background: var(--border); border-radius: 3px; }
.content::-webkit-scrollbar-thumb:hover { background: var(--border-light); }

.sidebar-open-btn {
  position: fixed;
  top: 12px;
  left: 12px;
  z-index: 10;
  background: var(--bg-card);
  color: var(--text-secondary);
  border: 1px solid var(--border);
  border-radius: 8px;
  width: 36px;
  height: 36px;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.2s;
}
.sidebar-open-btn:hover {
  background: var(--bg-card-hover);
  color: var(--text-primary);
  border-color: var(--border-light);
}

.placeholder {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  gap: 16px;
  color: var(--text-muted);
  font-size: 15px;
}

.loader {
  width: 32px;
  height: 32px;
  border: 3px solid var(--border);
  border-top-color: var(--accent);
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }

.empty-state svg {
  opacity: 0.5;
  margin-bottom: 4px;
}
.empty-title {
  font-size: 18px;
  font-weight: 600;
  color: var(--text-secondary);
}
.empty-sub {
  font-size: 14px;
  color: var(--text-muted);
  max-width: 300px;
  text-align: center;
  line-height: 1.5;
}
</style>
