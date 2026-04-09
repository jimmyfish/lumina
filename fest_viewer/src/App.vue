<script setup>
import { ref, onMounted } from 'vue'
import Sidebar from './components/Sidebar.vue'
import ReportDetail from './components/ReportDetail.vue'

const reports = ref({})
const selectedKey = ref(null)
const loading = ref(true)
const sidebarOpen = ref(true)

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
    const keys = Object.keys(all)
    if (keys.length && !selectedKey.value) {
      selectedKey.value = keys[0]
    }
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
      @select="selectedKey = $event"
      @refresh="fetchReports"
      @toggle="sidebarOpen = false"
    />
    <main class="content">
      <button v-if="!sidebarOpen" class="sidebar-open-btn" @click="sidebarOpen = true">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 12h18M3 6h18M3 18h18"/></svg>
      </button>
      <div v-if="loading" class="placeholder">
        <div class="loader"></div>
        <span>Loading reports...</span>
      </div>
      <div v-else-if="!selectedKey" class="placeholder">
        <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="#444" stroke-width="1.5"><path d="M9 17H7A5 5 0 017 7h2m6 10h2a5 5 0 000-10h-2m-6 5h6"/></svg>
        <span>Select a report from the sidebar</span>
      </div>
      <ReportDetail v-else :report="reports[selectedKey]" :reportKey="selectedKey" />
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
</style>
