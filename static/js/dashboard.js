(function () {
  "use strict";

  const COLOR = {
    primary: "#0d6efd",
    danger: "#dc3545",
    success: "#198754",
    warning: "#ffc107",
    secondary: "#6c757d",
    grid: "#dee2e6",
  };
  const PALETTE = [COLOR.primary, COLOR.danger, COLOR.success, COLOR.warning, COLOR.secondary, "#6610f2"];
  const PHASE_ORDER = [
    "EARLY_PHASE1",
    "PHASE1",
    "PHASE1|PHASE2",
    "PHASE2",
    "PHASE2|PHASE3",
    "PHASE3",
    "PHASE4",
    "NA",
  ];

  let phaseChart, statusChart, timelineChart;
  let currentRecords = [];
  let activeController = null;

  const el = (id) => document.getElementById(id);
  const esc = (s) =>
    String(s ?? "").replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])
    );
  const getCheckedValues = (containerId) =>
    Array.from(document.querySelectorAll(`#${containerId} input[type=checkbox]:checked`)).map((c) => c.value);

  const BADGE_CLASS = {
    RECRUITING: "text-bg-success",
    ENROLLING_BY_INVITATION: "text-bg-success",
    COMPLETED: "text-bg-primary",
    ACTIVE_NOT_RECRUITING: "text-bg-primary",
    TERMINATED: "text-bg-danger",
    WITHDRAWN: "text-bg-danger",
    SUSPENDED: "text-bg-danger",
    NO_LONGER_AVAILABLE: "text-bg-danger",
    NOT_YET_RECRUITING: "text-bg-warning",
    UNKNOWN: "text-bg-secondary",
  };

  function statusBadge(status) {
    const label = esc(String(status ?? "").replaceAll("_", " "));
    const cls = BADGE_CLASS[status] || "text-bg-secondary";
    return `<span class="badge ${cls}">${label}</span>`;
  }

  function renderStats(records) {
    el("stat-total").textContent = records.length;
    el("stat-recruiting").textContent = records.filter((r) => r.status === "RECRUITING").length;
    const countrySet = new Set();
    for (const r of records) {
      const list = Array.isArray(r.countries)
        ? r.countries
        : (r.country ? String(r.country).split(",").map((s) => s.trim()) : []);
      for (const c of list) {
        if (c && c !== "Not Specified") countrySet.add(c);
      }
    }
    el("stat-countries").textContent = countrySet.size;
  }

  function renderFetchedAt(iso) {
    if (!iso) return;
    const d = new Date(iso);
    el("fetched-at").textContent = `snapshot: ${d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}`;
  }

  function formatNctId(rawId) {
    const id = String(rawId ?? "").trim();
    if (/^NCT\d+$/.test(id)) {
      return `<a href="https://clinicaltrials.gov/study/${id}" target="_blank" rel="noopener noreferrer">${id}</a>`;
    }
    return esc(rawId);
  }

  function renderTable(records) {
    const tbody = el("trials-tbody");
    tbody.innerHTML = "";
    el("table-empty").hidden = records.length > 0;
    for (const r of records) {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td class="col-nct">${formatNctId(r.nct_id)}</td>
        <td class="col-title">${esc(r.title)}</td>
        <td>${statusBadge(r.status)}</td>
        <td>${esc(r.phase)}</td>
        <td>${esc(r.study_type)}</td>
        <td>${esc(r.country)}</td>
        <td>${esc(r.start_year ?? "—")}</td>
      `;
      tbody.appendChild(tr);
    }
  }

  function countBy(records, key) {
    const counts = {};
    for (const r of records) {
      const v = r[key] ?? "NA";
      counts[v] = (counts[v] || 0) + 1;
    }
    return counts;
  }

  function getPhaseOrder() {
    const domOrder = Array.from(
      document.querySelectorAll("#f-phase input[type=checkbox]")
    ).map((c) => c.value);
    return domOrder.length ? domOrder : PHASE_ORDER;
  }

  function renderPhaseChart(records) {
    const counts = countBy(records, "phase");
    const order = getPhaseOrder();
    const known = order.filter((p) => Object.prototype.hasOwnProperty.call(counts, p));
    const extra = Object.keys(counts).filter((p) => !order.includes(p));
    const labels = [...known, ...extra];
    const data = labels.map((l) => counts[l]);
    if (phaseChart) phaseChart.destroy();
    phaseChart = new Chart(el("chart-phase"), {
      type: "bar",
      data: {
        labels,
        datasets: [{ data, backgroundColor: PALETTE, maxBarThickness: 34 }],
      },
      options: {
        indexAxis: "y",
        plugins: { legend: { display: false } },
        scales: {
          x: { grid: { color: COLOR.grid }, beginAtZero: true, ticks: { precision: 0 } },
          y: { grid: { display: false } },
        },
        maintainAspectRatio: false,
      },
    });
  }

  function renderStatusChart(records) {
    const counts = countBy(records, "status");
    const labels = Object.keys(counts);
    const data = Object.values(counts);
    if (statusChart) statusChart.destroy();
    statusChart = new Chart(el("chart-status"), {
      type: "bar",
      data: {
        labels: labels.map((l) => l.replaceAll("_", " ")),
        datasets: [{ data, backgroundColor: COLOR.primary, maxBarThickness: 34 }],
      },
      options: {
        plugins: { legend: { display: false } },
        scales: {
          x: { grid: { display: false } },
          y: { grid: { color: COLOR.grid }, beginAtZero: true, ticks: { precision: 0 } },
        },
        maintainAspectRatio: false,
      },
    });
  }

  function renderTimelineChart(records) {
    const counts = {};
    for (const r of records) {
      if (r.start_year) counts[r.start_year] = (counts[r.start_year] || 0) + 1;
    }
    const rawYears = Object.keys(counts).map(Number).sort((a, b) => a - b);
    const years = [];
    if (rawYears.length > 0) {
      const minYear = rawYears[0];
      const maxYear = rawYears[rawYears.length - 1];
      for (let y = minYear; y <= maxYear; y++) {
        years.push(y);
      }
    }
    const data = years.map((y) => counts[y] || 0);
    if (timelineChart) timelineChart.destroy();
    timelineChart = new Chart(el("chart-timeline"), {
      type: "line",
      data: {
        labels: years,
        datasets: [{
          data,
          borderColor: COLOR.danger,
          backgroundColor: "transparent",
          fill: false,
          tension: 0,
          pointRadius: 2,
          pointBackgroundColor: COLOR.danger,
          borderWidth: 1.5,
        }],
      },
      options: {
        plugins: { legend: { display: false } },
        scales: {
          x: { grid: { display: false } },
          y: { grid: { color: COLOR.grid }, beginAtZero: true, ticks: { precision: 0 } },
        },
        maintainAspectRatio: false,
      },
    });
  }

  function toCsv(records) {
    const cols = ["nct_id", "title", "status", "phase", "study_type", "organization", "interventions", "country", "start_year"];
    const escape = (v) => {
      let s = String(v ?? "");
      if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
      return `"${s.replaceAll('"', '""')}"`;
    };
    const header = cols.join(",");
    const rows = records.map((r) => cols.map((c) => escape(r[c])).join(","));
    return [header, ...rows].join("\r\n");
  }

  function downloadCsv() {
    if (!currentRecords.length) return;
    const csv = toCsv(currentRecords);
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    const stamp = new Date().toISOString().slice(0, 10);
    a.href = url;
    a.download = `neuroregen_trials_${stamp}.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  function clearResults(errorMsg) {
    currentRecords = [];
    el("csv-btn").disabled = true;
    el("stat-total").textContent = "–";
    el("stat-recruiting").textContent = "–";
    el("stat-countries").textContent = "–";
    if (phaseChart) { phaseChart.destroy(); phaseChart = null; }
    if (statusChart) { statusChart.destroy(); statusChart = null; }
    if (timelineChart) { timelineChart.destroy(); timelineChart = null; }
    el("trials-tbody").innerHTML = "";
    el("table-empty").hidden = true;
    el("truncation-notice").hidden = true;
    el("truncation-notice").textContent = "";
    const banner = el("error-banner");
    banner.textContent = errorMsg;
    banner.hidden = false;
    el("fetched-at").textContent = `error: ${errorMsg}`;
  }

  function renderTruncation(payload) {
    const notice = el("truncation-notice");
    if (!payload.truncated) {
      notice.hidden = true;
      notice.textContent = "";
      return;
    }
    const totalText = typeof payload.total_count === "number"
      ? ` (${payload.total_count.toLocaleString()} total studies matched in registry)`
      : "";
    notice.textContent = `Results were truncated to the first fetched batch${totalText}. Narrow your condition or keyword filters for a complete view.`;
    notice.hidden = false;
  }

  async function loadDashboard() {
    if (activeController) activeController.abort();
    const controller = new AbortController();
    activeController = controller;

    const btn = el("run-btn");
    btn.disabled = true;
    btn.querySelector("span").textContent = "Fetching…";

    const params = new URLSearchParams();
    params.set("condition", el("f-condition").value);
    params.set("keyword", el("f-keyword").value);
    const statuses = getCheckedValues("f-status");
    const phases = getCheckedValues("f-phase");
    if (statuses.length) statuses.forEach((s) => params.append("status", s));
    else params.set("status", "");
    if (phases.length) phases.forEach((p) => params.append("phase", p));
    else params.set("phase", "");

    try {
      const res = await fetch(`/api/trials?${params.toString()}`, { signal: controller.signal });
      const contentType = res.headers.get("content-type") || "";
      if (!res.ok) {
        let msg = `HTTP ${res.status}`;
        if (contentType.includes("application/json")) {
          try {
            const errBody = await res.json();
            if (errBody && errBody.error) msg = errBody.error;
          } catch (_) {}
        }
        throw new Error(msg);
      }
      if (!contentType.includes("application/json")) {
        throw new Error("Unexpected non-JSON response from server");
      }
      const payload = await res.json();
      const records = Array.isArray(payload.records) ? payload.records : [];

      el("error-banner").hidden = true;
      el("error-banner").textContent = "";
      renderStats(records);
      renderFetchedAt(payload.fetched_at);
      renderTruncation(payload);
      renderTable(records);
      renderPhaseChart(records);
      renderStatusChart(records);
      renderTimelineChart(records);
      currentRecords = records;
      el("csv-btn").disabled = records.length === 0;
    } catch (err) {
      if (err && err.name === "AbortError") return;
      clearResults(err.message || "Request failed");
    } finally {
      if (activeController === controller) {
        activeController = null;
        btn.disabled = false;
        btn.querySelector("span").textContent = "Update dashboard";
      }
    }
  }

  el("filter-form").addEventListener("submit", (e) => {
    e.preventDefault();
    loadDashboard();
  });
  el("csv-btn").addEventListener("click", downloadCsv);
  el("csv-btn").disabled = true;
  loadDashboard();
})();
