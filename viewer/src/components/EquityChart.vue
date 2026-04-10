<script setup>
import { computed, ref } from 'vue'
import { Line } from 'vue-chartjs'
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  Filler,
  Tooltip,
  Legend,
} from 'chart.js'

ChartJS.register(CategoryScale, LinearScale, PointElement, LineElement, Filler, Tooltip, Legend)

const props = defineProps({
  equity: Object,
  chartKey: String,
  initialBalance: { type: Number, default: 10000 },
  darkMode: Boolean,
})

const chartData = computed(() => {
  const values = props.equity.value
  const times = props.equity.time.map(t => {
    const d = new Date(t)
    return d.toLocaleDateString('en', { month: 'short', day: 'numeric', year: '2-digit' })
  })

  // Compute drawdown series
  let peak = values[0]
  const drawdown = values.map(v => {
    if (v > peak) peak = v
    return v - peak
  })

  return {
    labels: times,
    datasets: [
      {
        label: 'Equity',
        data: values,
        borderColor: '#3b82f6',
        backgroundColor: (ctx) => {
          if (!ctx.chart.chartArea) return 'rgba(59, 130, 246, 0.08)'
          const gradient = ctx.chart.ctx.createLinearGradient(0, ctx.chart.chartArea.top, 0, ctx.chart.chartArea.bottom)
          gradient.addColorStop(0, 'rgba(59, 130, 246, 0.2)')
          gradient.addColorStop(1, 'rgba(59, 130, 246, 0.01)')
          return gradient
        },
        fill: true,
        pointRadius: 0,
        pointHitRadius: 6,
        borderWidth: 2,
        tension: 0.3,
        order: 1,
      },
      {
        label: 'Drawdown',
        data: drawdown,
        borderColor: 'rgba(239, 68, 68, 0.6)',
        backgroundColor: 'rgba(239, 68, 68, 0.08)',
        fill: true,
        pointRadius: 0,
        borderWidth: 1,
        tension: 0.3,
        yAxisID: 'dd',
        order: 2,
      },
    ],
  }
})

const chartOptions = computed(() => {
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
    interaction: {
      mode: 'index',
      intersect: false,
    },
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: bgCard,
        titleColor: textMuted,
        bodyColor: textPrimary,
        borderColor: borderLight,
        borderWidth: 1,
        padding: 10,
        displayColors: true,
        titleFont: { size: 11 },
        bodyFont: { size: 12, family: "'JetBrains Mono', monospace" },
        callbacks: {
          label: (ctx) => {
            if (ctx.datasetIndex === 0) return ` Equity: $${ctx.raw.toFixed(2)}`
            return ` Drawdown: $${ctx.raw.toFixed(2)}`
          }
        }
      },
    },
    scales: {
      x: {
        display: true,
        ticks: {
          maxTicksLimit: 10,
          color: textMuted,
          font: { size: 10, family: "'JetBrains Mono', monospace" },
          maxRotation: 0,
        },
        grid: { color: border, drawBorder: false },
      },
      y: {
        position: 'left',
        ticks: {
          color: textMuted,
          font: { size: 10, family: "'JetBrains Mono', monospace" },
          callback: (v) => '$' + v.toLocaleString(),
        },
        grid: { color: border, drawBorder: false },
      },
      dd: {
        position: 'right',
        ticks: {
          color: '#7f1d1d',
          font: { size: 10, family: "'JetBrains Mono', monospace" },
          callback: (v) => '$' + v.toFixed(0),
        },
        grid: { display: false },
      },
    },
  }
})
</script>

<template>
  <div class="chart-wrap">
    <div class="chart-legend">
      <span class="legend-item"><span class="legend-dot equity-dot"></span> Equity</span>
      <span class="legend-item"><span class="legend-dot dd-dot"></span> Drawdown</span>
    </div>
    <div class="chart-container">
      <Line :key="chartKey" :data="chartData" :options="chartOptions" />
    </div>
  </div>
</template>

<style scoped>
.chart-wrap {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 16px 16px 8px;
}

.chart-legend {
  display: flex;
  gap: 16px;
  padding: 0 4px 8px;
  font-size: 11px;
  color: var(--text-muted);
}
.legend-item {
  display: flex;
  align-items: center;
  gap: 5px;
}
.legend-dot {
  width: 8px;
  height: 3px;
  border-radius: 1px;
}
.equity-dot { background: #3b82f6; }
.dd-dot { background: #ef4444; }

.chart-container {
  height: 340px;
}
</style>
