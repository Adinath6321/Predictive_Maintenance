"use strict";
const SENSORS = window.SENSORS, UNITS = window.UNITS;
const COLORS = { temperature:"#ff7b72", vibration:"#d2a8ff", pressure:"#79c0ff", rpm:"#7ee787", current:"#ffa657" };
const charts = {};
const cards = {};
let selected = null;
let threshold = 0.7;

const $ = (id) => document.getElementById(id);
const fmt = (v, d = 1) => (v === null || v === undefined ? "n/a" : Number(v).toFixed(d));
const clock = (iso) => new Date(iso).toLocaleTimeString();

async function getJSON(url, opts) {
  const r = await fetch(url, opts);
  if (!r.ok) throw new Error(url + " -> " + r.status);
  return r.json();
}

function makeChart(canvasId, label, color, yRange) {
  const datasets = [{ label, data: [], borderColor: color, borderWidth: 1.6, pointRadius: 0, tension: 0.2, spanGaps: false }];
  if (yRange) datasets.push({ label: "threshold", data: [], borderColor: "#f85149", borderDash: [6, 4], borderWidth: 1, pointRadius: 0 });
  return new Chart($(canvasId), {
    type: "line",
    data: { labels: [], datasets },
    options: {
      animation: false, maintainAspectRatio: false, responsive: true,
      plugins: { legend: { display: !!yRange, labels: { color: "#8b9bb0", boxWidth: 12 } } },
      scales: {
        x: { ticks: { color: "#8b9bb0", maxTicksLimit: 6 }, grid: { color: "#243040" } },
        y: { ticks: { color: "#8b9bb0" }, grid: { color: "#243040" }, ...(yRange ? { min: 0, max: 1 } : {}) },
      },
    },
  });
}

function initCharts() {
  charts.prob = makeChart("chart-prob", "failure probability", "#58a6ff", true);
  SENSORS.forEach((s) => (charts[s] = makeChart("chart-" + s, s, COLORS[s], false)));
}

function ensureCard(id) {
  if (cards[id]) return cards[id];
  const el = document.createElement("div");
  el.className = "card";
  el.innerHTML = `
    <div class="card-head"><span class="mid">${id}</span><span class="badge">OK</span></div>
    <div class="prob"><div class="bar"><div class="fill"></div><div class="thr"></div></div><span class="pv">0%</span></div>
    <table class="sensors">${SENSORS.map((s) => `<tr data-s="${s}"><td>${s}</td><td>-</td></tr>`).join("")}</table>
    <div class="meta"></div>
    <button type="button">Inject fault</button>`;
  el.addEventListener("click", () => select(id));
  el.querySelector("button").addEventListener("click", async (e) => {
    e.stopPropagation();
    await getJSON("/api/inject_fault/" + id, { method: "POST" });
  });
  $("cards").appendChild(el);
  cards[id] = el;
  if (!selected) select(id);
  return el;
}

function select(id) {
  selected = id;
  Object.entries(cards).forEach(([k, el]) => el.classList.toggle("selected", k === id));
  $("sel-name").textContent = id;
  $("sel-name2").textContent = id;
  refreshHistory();
}

function renderCard(m) {
  const el = ensureCard(m.machine_id);
  const status = m.status.replace(" ", "");
  el.className = `card s-${status}` + (m.machine_id === selected ? " selected" : "");
  const badge = el.querySelector(".badge");
  badge.textContent = m.status;
  badge.className = "badge " + status;
  const fill = el.querySelector(".fill");
  fill.style.width = (m.probability * 100).toFixed(0) + "%";
  fill.className = "fill " + status;
  el.querySelector(".thr").style.left = threshold * 100 + "%";
  el.querySelector(".pv").textContent = (m.probability * 100).toFixed(0) + "%";
  SENSORS.forEach((s) => {
    const cells = el.querySelector(`tr[data-s="${s}"]`).children;
    const v = m.sensors[s];
    cells[1].textContent = v === null ? "missing" : `${fmt(v, s === "vibration" || s === "current" ? 2 : 1)} ${UNITS[s]}`;
    cells[1].className = v === null ? "miss" : "";
  });
  const q = m.quality;
  const parts = [`missing data: ${(q.missing_rate * 100).toFixed(1)}%`];
  if (q.shift_flag) parts.push(`<span class="flag">baseline shift: ${q.shifted_sensors.join(", ")}</span>`);
  if (m.status !== "OK" && m.drivers.length) parts.push("drivers: " + m.drivers.map((d) => `${d.sensor} (z=${d.z})`).join(", "));
  if (m.recent_failure) parts.push(`<span class="fail">Breakdown occurred - machine replaced</span>`);
  el.querySelector(".meta").innerHTML = parts.join("<br>");
}

async function refreshState() {
  try {
    const data = await getJSON("/api/state");
    threshold = data.threshold;
    $("thr").textContent = (data.threshold * 100).toFixed(0) + "%";
    $("tick").textContent = data.tick;
    $("conn").textContent = "live";
    $("conn").className = "pill live";
    data.machines.forEach(renderCard);
  } catch (e) {
    $("conn").textContent = "disconnected";
    $("conn").className = "pill down";
  }
}

async function refreshHistory() {
  if (!selected) return;
  try {
    const h = await getJSON(`/api/history/${selected}?limit=120`);
    const labels = h.ts.map(clock);
    charts.prob.data.labels = labels;
    charts.prob.data.datasets[0].data = h.probability;
    charts.prob.data.datasets[1].data = labels.map(() => h.threshold);
    charts.prob.update("none");
    SENSORS.forEach((s) => {
      charts[s].data.labels = labels;
      charts[s].data.datasets[0].data = h.sensors[s];
      charts[s].update("none");
    });
  } catch (e) { /* next poll will retry */ }
}

async function refreshAlerts() {
  try {
    const alerts = await getJSON("/api/alerts");
    $("no-alerts").style.display = alerts.length ? "none" : "block";
    const rows = alerts.map((a) => {
      const drivers = a.drivers.map((d) => `${d.sensor} (z=${d.z})`).join(", ");
      const delivery = Object.entries(a.delivery).map(([k, v]) => `${k}: ${v}`).join(" | ");
      return `<tr><td>${clock(a.ts)}</td><td>${a.machine_id}</td><td>${(a.probability * 100).toFixed(0)}%</td><td>${drivers}</td><td class="muted">${delivery}</td></tr>`;
    });
    document.querySelector("#alerts tbody").innerHTML = rows.join("");
  } catch (e) { /* ignore */ }
}

initCharts();
refreshState();
setInterval(refreshState, 1000);
setInterval(refreshHistory, 1000);
setInterval(refreshAlerts, 2000);
