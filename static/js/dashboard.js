/**
 * Mushroom Grading System - Dashboard Interactive Logic
 * iOS Glassmorphism Interface
 */

document.addEventListener('DOMContentLoaded', () => {
  initLiveClock();
  initTrendChart();
  initDonutChart();
  initModalHandling();
  initLiveSimulatedFeed();
  initRecentTableScroller();
});

function initRecentTableScroller() {
  const scroller = document.getElementById('recentTableScroll');
  if (!scroller) return;

  let dragging = false;
  let startX = 0;
  let startY = 0;
  let scrollLeft = 0;
  let scrollTop = 0;

  scroller.addEventListener('mousedown', (event) => {
    if (event.button !== 0) return;
    dragging = true;
    startX = event.pageX;
    startY = event.pageY;
    scrollLeft = scroller.scrollLeft;
    scrollTop = scroller.scrollTop;
    scroller.classList.add('is-dragging');
  });

  window.addEventListener('mousemove', (event) => {
    if (!dragging) return;
    event.preventDefault();
    scroller.scrollLeft = scrollLeft - (event.pageX - startX);
    scroller.scrollTop = scrollTop - (event.pageY - startY);
  });

  window.addEventListener('mouseup', () => {
    if (!dragging) return;
    dragging = false;
    scroller.classList.remove('is-dragging');
  });
}

/* 1. Real-time Live Clock */
function initLiveClock() {
  const dateElement = document.querySelector('#spaPageHost #liveDateBadge') || document.getElementById('liveDateBadge');
  if (!dateElement) return;

  if (window._dashboardClockInterval) {
    clearInterval(window._dashboardClockInterval);
    window._dashboardClockInterval = null;
  }

  const days = ['Min', 'Sen', 'Sel', 'Rab', 'Kam', 'Jum', 'Sab'];
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des'];

  function update() {
    if (!dateElement.isConnected) {
      if (window._dashboardClockInterval) {
        clearInterval(window._dashboardClockInterval);
        window._dashboardClockInterval = null;
      }
      return;
    }
    const now = new Date();
    const dayName = days[now.getDay()];
    const date = now.getDate();
    const month = months[now.getMonth()];
    const year = now.getFullYear();
    const hours = String(now.getHours()).padStart(2, '0');
    const minutes = String(now.getMinutes()).padStart(2, '0');

    dateElement.textContent = `${dayName}, ${date} ${month} ${year} • ${hours}:${minutes} WIB`;
  }

  update();
  window._dashboardClockInterval = setInterval(update, 1000);
}

/* 2. Tren Hasil Grading Area Chart (Chart.js) — Fokus % Jamur Sehat Harian */
let trendChartInstance = null;
function initTrendChart() {
  const ctx = document.getElementById('trendChart');
  if (!ctx) return;

  const dropdown = document.getElementById('trendRangeDropdown');
  const rangeSelect = document.getElementById('trendRangeSelect');
  if (rangeSelect && !rangeSelect.dataset.bound) {
    rangeSelect.dataset.bound = 'true';
    rangeSelect.addEventListener('change', () => initTrendChart());
  }
  if (dropdown && !dropdown.dataset.bound) {
    dropdown.dataset.bound = 'true';
    const btn = document.getElementById('trendRangeBtn');
    const labelEl = document.getElementById('trendRangeLabel');

    btn?.addEventListener('click', (e) => {
      e.stopPropagation();
      const isOpen = dropdown.classList.toggle('open');
      btn.setAttribute('aria-expanded', String(isOpen));
    });

    dropdown.querySelectorAll('.custom-dropdown-item').forEach(item => {
      item.addEventListener('click', (e) => {
        e.stopPropagation();
        dropdown.dataset.value = item.dataset.value || '7';
        if (labelEl) labelEl.textContent = item.dataset.label || item.textContent.trim();
        dropdown.querySelectorAll('.custom-dropdown-item').forEach(el => {
          el.classList.toggle('active', el === item);
          el.setAttribute('aria-selected', String(el === item));
        });
        dropdown.classList.remove('open');
        btn?.setAttribute('aria-expanded', 'false');
        initTrendChart();
      });
    });

    if (!window._trendDropdownDocClickBound) {
      window._trendDropdownDocClickBound = true;
      document.addEventListener('click', (e) => {
        const dd = document.getElementById('trendRangeDropdown');
        if (dd && !dd.contains(e.target)) {
          dd.classList.remove('open');
          document.getElementById('trendRangeBtn')?.setAttribute('aria-expanded', 'false');
        }
      });
    }
  }

  if (trendChartInstance) {
    trendChartInstance.destroy();
    trendChartInstance = null;
  }

  const allDays = Array.isArray(window.SERVER_STATS?.per_hari) ? window.SERVER_STATS.per_hari : [];
  const dayMap = new Map(allDays.filter(d => d && d.tanggal).map(d => [d.tanggal, d]));

  function formatYmdLocal(dateObj) {
    const y = dateObj.getFullYear();
    const m = String(dateObj.getMonth() + 1).padStart(2, '0');
    const day = String(dateObj.getDate()).padStart(2, '0');
    return `${y}-${m}-${day}`;
  }

  const today = new Date();
  today.setHours(0, 0, 0, 0);

  const rangeVal = rangeSelect
    ? (rangeSelect.value || '7')
    : (dropdown ? (dropdown.dataset.value || '7') : '7');
  const totalDays = rangeVal === 'month' ? today.getDate() : Number(rangeVal);
  const dateKeys = [];
  for (let i = totalDays - 1; i >= 0; i--) {
    const d = new Date(today);
    d.setDate(today.getDate() - i);
    dateKeys.push(formatYmdLocal(d));
  }

  const labels = dateKeys.map(ymd => `${ymd.slice(8, 10)}/${ymd.slice(5, 7)}`);
  const sehatPercentages = dateKeys.map(ymd => {
    const entry = dayMap.get(ymd);
    if (!entry || !entry.total) return 0;
    return Number(((entry.sehat / entry.total) * 100).toFixed(1));
  });

  const chartCtx = ctx.getContext('2d');
  const greenGradient = chartCtx.createLinearGradient(0, 0, 0, 220);
  greenGradient.addColorStop(0, 'rgba(52, 199, 89, 0.42)');
  greenGradient.addColorStop(1, 'rgba(52, 199, 89, 0.02)');

  trendChartInstance = new Chart(ctx, {
    type: 'line',
    data: {
      labels: labels,
      datasets: [
        {
          label: 'Jamur Sehat (%)',
          data: sehatPercentages,
          borderColor: '#34C759',
          backgroundColor: greenGradient,
          fill: true,
          tension: 0.4,
          cubicInterpolationMode: 'monotone',
          borderWidth: 2.5,
          pointBackgroundColor: '#FFFFFF',
          pointBorderColor: '#34C759',
          pointBorderWidth: 2,
          pointRadius: 4.5,
          pointHoverRadius: 6.5,
          pointHitRadius: 14,
        }
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: {
        mode: 'index',
        intersect: false,
      },
      plugins: {
        legend: {
          display: false
        },
        tooltip: {
          backgroundColor: 'rgba(255, 255, 255, 0.94)',
          titleColor: '#0F172A',
          bodyColor: '#15803D',
          borderColor: 'rgba(52, 199, 89, 0.35)',
          borderWidth: 1,
          cornerRadius: 12,
          boxPadding: 6,
          usePointStyle: true,
          bodyFont: {
            weight: '700'
          },
          padding: 12,
          callbacks: {
            label: function (context) {
              const day = dayMap.get(dateKeys[context.dataIndex]);
              if (!day || !day.total) return ' Belum ada grading';
              return ` Sehat: ${context.parsed.y}% (${day.sehat}/${day.total} jamur)`;
            }
          }
        }
      },
      scales: {
        x: {
          grid: {
            display: false,
          },
          ticks: {
            color: '#64748B',
            font: {
              size: 11,
              weight: '600'
            }
          }
        },
        y: {
          min: 0,
          max: 100,
          border: {
            dash: [4, 4],
          },
          grid: {
            color: 'rgba(226, 232, 240, 0.6)',
          },
          ticks: {
            color: '#64748B',
            font: {
              size: 11,
              weight: '600'
            },
            stepSize: 25,
            callback: function (value) {
              return value + '%';
            }
          }
        }
      }
    }
  });
}

/* 3. Distribusi Kategori Donut Chart */
let donutChartInstance = null;
function initDonutChart() {
  const ctx = document.getElementById('donutChart');
  if (!ctx) return;
  if (donutChartInstance) {
    donutChartInstance.destroy();
    donutChartInstance = null;
  }

  const centerLabel = document.querySelector('.donut-center-label');
  const kat6 = window.SERVER_STATS?.kat6 || {};
  const kat6Labels = [
    'Healthy',
    'Bacterial Blotch Tidak Cacat',
    'Bacterial Blotch Cacat',
    'Dry Bubble',
    'Cobweb Disease',
    'Wet Bubble'
  ];
  const kat6Colors = ['#4ADE80', '#3B82F6', '#7C3AED', '#F59E0B', '#EC4899', '#EF4444'];
  const donutData = kat6Labels.map(name => Number(kat6[name] ?? 0));
  const totalCount = donutData.reduce((a, b) => a + b, 0);
  const isEmpty = totalCount === 0;

  donutChartInstance = new Chart(ctx, {
    type: 'doughnut',
    data: {
      labels: isEmpty ? ['Belum ada data'] : kat6Labels,
      datasets: [{
        data: isEmpty ? [1] : donutData,
        backgroundColor: isEmpty ? ['#E2E8F0'] : kat6Colors,
        borderWidth: 3,
        borderColor: '#FFFFFF',
        hoverOffset: isEmpty ? 0 : 6
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      cutout: '76%',
      onHover: (event, activeElements) => {
        if (!centerLabel) return;
        if (activeElements && activeElements.length > 0) {
          centerLabel.classList.add('is-hidden');
        } else {
          centerLabel.classList.remove('is-hidden');
        }
      },
      onClick: (event, activeElements) => {
        if (!centerLabel) return;
        if (activeElements && activeElements.length > 0) {
          centerLabel.classList.add('is-hidden');
        }
      },
      plugins: {
        legend: {
          display: false // We use custom HTML legend matching the design
        },
        tooltip: {
          enabled: !isEmpty,
          backgroundColor: 'rgba(255, 255, 255, 0.98)',
          titleColor: '#0F172A',
          bodyColor: '#334155',
          borderColor: 'rgba(226, 232, 240, 0.95)',
          borderWidth: 1.5,
          cornerRadius: 12,
          padding: 10,
          boxPadding: 4,
          usePointStyle: true,
          callbacks: {
            label: function (context) {
              const value = context.parsed || 0;
              const pct = totalCount > 0 ? ((value / totalCount) * 100).toFixed(1) : '0.0';
              return ` ${value} (${pct}%)`;
            }
          }
        }
      }
    }
  });

  // Restore center label smoothly when pointer leaves the chart area
  ctx.addEventListener('mouseleave', () => {
    if (centerLabel) {
      centerLabel.classList.remove('is-hidden');
    }
  });
}

/* 4. Inspection Detail Modal Handling */
const inspectionData = {
  '001': {
    id: '001',
    img: 'https://images.unsplash.com/photo-1504280390367-361c6d9f38f4?q=80&w=600&auto=format&fit=crop',
    aiClass: 'Healthy (Confidence: 98.4%)',
    discoloration: '0.8%',
    category: 'Jamur Sehat',
    categoryClass: 'healthy',
    servoTarget: 'Kotak 1: Jamur Sehat',
    time: '10:23 WIB - 27 Okt 2025',
    notes: 'Kondisi payung dan tudung jamur putih bersih, tanpa bercak patogen.'
  },
  '002': {
    id: '002',
    img: 'https://images.unsplash.com/photo-1546069901-ba9599a7e63c?q=80&w=600&auto=format&fit=crop',
    aiClass: 'Bacterial Blotch (Confidence: 94.1%)',
    discoloration: '6.4%',
    category: 'BB - Tidak Cacat',
    categoryClass: 'bb-safe',
    servoTarget: 'Kotak 2: BB Tidak Cacat',
    time: '10:22 WIB - 27 Okt 2025',
    notes: 'Bercak cokelat ringan seluas 6.4%, masih di bawah ambang batas cacat (10%). Aman untuk konsumsi olahan.'
  },
  '003': {
    id: '003',
    img: 'https://images.unsplash.com/photo-1504280390367-361c6d9f38f4?q=80&w=600&auto=format&fit=crop',
    aiClass: 'Healthy (Confidence: 97.9%)',
    discoloration: '1.2%',
    category: 'Jamur Sehat',
    categoryClass: 'healthy',
    servoTarget: 'Kotak 1: Jamur Sehat',
    time: '10:21 WIB - 27 Okt 2025',
    notes: 'Permukaan jamur mulus, tekstur kokoh, kualitas Grade A.'
  },
  '004': {
    id: '004',
    img: 'https://images.unsplash.com/photo-1546069901-ba9599a7e63c?q=80&w=600&auto=format&fit=crop',
    aiClass: 'Bacterial Blotch (Confidence: 96.8%)',
    discoloration: '15.7%',
    category: 'BB - Cacat',
    categoryClass: 'bb-defect',
    servoTarget: 'Kotak 3: BB Cacat',
    time: '10:19 WIB - 27 Okt 2025',
    notes: 'Diskolorasi mencapai 15.7% (melebihi ambang batas toleransi 10%). Masuk kategori sortiran cacat.'
  },
  '005': {
    id: '005',
    img: 'https://images.unsplash.com/photo-1546069901-ba9599a7e63c?q=80&w=600&auto=format&fit=crop',
    aiClass: 'Dry Bubble (Verticillium fungicola) (Confidence: 95.2%)',
    discoloration: '32.5%',
    category: 'Tidak Layak Konsumsi',
    categoryClass: 'unfit',
    servoTarget: 'Kotak 4: Jamur Tidak Layak',
    time: '10:18 WIB - 27 Okt 2025',
    notes: 'Terdeteksi penyakit Dry Bubble dengan deformasi struktur jamur. Ditolak untuk konsumsi.'
  }
};

function initModalHandling() {
  const modalOverlay = document.getElementById('detailModal');
  const closeBtn = document.getElementById('closeModalBtn');
  const detailButtons = document.querySelectorAll('.btn-detail');

  detailButtons.forEach(btn => {
    btn.addEventListener('click', (e) => {
      const row = e.target.closest('tr');
      const id = row.getAttribute('data-id');
      const data = inspectionData[id];
      if (data) {
        document.getElementById('modalId').textContent = `Mushroom #${data.id}`;
        document.getElementById('modalImage').src = data.img;
        document.getElementById('modalAiClass').textContent = data.aiClass;
        document.getElementById('modalDiscoloration').textContent = data.discoloration;
        document.getElementById('modalTarget').textContent = data.servoTarget;
        document.getElementById('modalTime').textContent = data.time;
        document.getElementById('modalNotes').textContent = data.notes;

        const catBadge = document.getElementById('modalCategory');
        catBadge.textContent = data.category;
        catBadge.className = `badge-grade ${data.categoryClass}`;

        modalOverlay.classList.add('active');
      }
    });
  });

  if (closeBtn) {
    closeBtn.addEventListener('click', () => {
      modalOverlay.classList.remove('active');
    });
  }

  modalOverlay?.addEventListener('click', (e) => {
    if (e.target === modalOverlay) {
      modalOverlay.classList.remove('active');
    }
  });
}

/* 5. Simulated Live Conveyor Camera Feed Pulse */
function initLiveSimulatedFeed() {
  const statusText = document.querySelector('.detection-status-text span');
  if (!statusText) return;

  const states = [
    'Deteksi berjalan...',
    'Objek terdeteksi: Jamur Kancing',
    'Menghitung % diskolorasi...',
    'Keputusan: Jamur Sehat (Servo 1 Aktif)'
  ];
  let stateIndex = 0;

  setInterval(() => {
    stateIndex = (stateIndex + 1) % states.length;
    if (statusText) {
      statusText.textContent = states[stateIndex];
    }
  }, 4500);
}
