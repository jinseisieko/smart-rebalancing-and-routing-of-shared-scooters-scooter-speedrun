"use strict";

const $ = (id) => document.getElementById(id);
const actionButtons = ["solve-button", "start-button", "step-button", "auto-button", "reset-button", "block-button", "unblock-button", "traffic-button"];
let snapshot = null;
let autoTimer = null;
let busy = false;
let toastTimer = null;
let loadedScenarioId = null;

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (character) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;"})[character]);
}

function formatNumber(value, digits = 1) {
  return Number.isFinite(Number(value)) ? Number(value).toFixed(digits) : "—";
}

function showToast(message, error = false) {
  const toast = $("toast");
  toast.textContent = message;
  toast.className = `toast visible${error ? " error" : ""}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toast.className = "toast"; }, 3600);
}

function setBusy(value) {
  busy = value;
  actionButtons.forEach((id) => { $(id).disabled = value; });
}

async function request(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {"Content-Type": "application/json", ...(options.headers || {})},
  });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || `Request failed (${response.status})`);
  return payload;
}

async function operate(path, body = {}, successMessage = "") {
  if (busy) return;
  setBusy(true);
  try {
    snapshot = await request(path, {method: "POST", body: JSON.stringify(body)});
    render();
    if (successMessage) showToast(successMessage);
  } catch (error) {
    showToast(error.message, true);
  } finally {
    setBusy(false);
  }
}

function currentMetrics() {
  const simulationMetrics = snapshot?.simulation?.metrics || {};
  if (Object.keys(simulationMetrics).length) return simulationMetrics;
  return snapshot?.solution?.metrics || {};
}

function renderMetrics() {
  const metrics = currentMetrics();
  $("metric-unmet").textContent = metrics.unmet_target ?? "—";
  const coverage = metrics.collection_coverage;
  $("metric-collection").textContent = Number.isFinite(coverage) ? `${Math.round(coverage * 100)}%` : "—";
  $("metric-distance").textContent = formatNumber(metrics.total_distance_km, 1);
  $("metric-makespan").textContent = formatNumber(metrics.makespan_minutes, 1);
  $("metric-score").textContent = formatNumber(metrics.score, 1);
}

function renderEvents(events) {
  $("event-count").textContent = `${events.length} event${events.length === 1 ? "" : "s"}`;
  if (!events.length) {
    $("event-log").innerHTML = '<li class="quiet">No operational events yet.</li>';
    return;
  }
  $("event-log").innerHTML = [...events].reverse().map((event) => {
    let className = "";
    if (event.kind === "route_replanned") className = "replan";
    if (event.kind.includes("blocked") || event.kind.includes("stuck")) className = "incident";
    if (event.kind === "route_completed") className = "success";
    let detail = "";
    if (event.kind === "route_replanned") {
      const data = event.details;
      detail = `<br>${escapeHtml((data.old_edge_ids || []).join(" → "))} <b>to</b> ${escapeHtml((data.new_edge_ids || []).join(" → "))}`;
    }
    return `<li class="${className}"><small>${escapeHtml(event.kind.replaceAll("_", " "))}</small>${escapeHtml(event.message)}${detail}</li>`;
  }).join("");
}

function routeMarkup(route, simulationRoute) {
  const stops = simulationRoute ? route.stops.map((stop) => ({
    station_id: stop.place_id, pickup: stop.pickup, drop: stop.drop, collect: stop.collect,
  })) : route.stops;
  const chips = stops.map((stop) => {
    const actions = [["P", stop.pickup], ["D", stop.drop], ["C", stop.collect]]
      .filter(([, value]) => value).map(([label, value]) => `${label}${value}`).join(" ");
    return `<span class="stop"><b>${escapeHtml(stop.station_id)}</b>${actions ? `<span>${actions}</span>` : ""}</span>`;
  });
  return ['<span class="stop"><b>depot</b></span>', ...chips].join('<span class="stop-arrow">→</span>');
}

function renderRoutes() {
  const simulationRoutes = snapshot?.simulation?.routes || [];
  const solutionRoutes = snapshot?.solution?.solution?.routes || [];
  const routes = simulationRoutes.length ? simulationRoutes : solutionRoutes;
  if (!routes.length) {
    $("route-list").innerHTML = '<div class="empty-state">Solve the scenario to generate allocation plans and van route sheets.</div>';
    return;
  }
  const completed = new Map((snapshot?.solution?.routes || []).map((route) => [route.truck_id, route]));
  $("route-list").innerHTML = routes.map((route) => {
    const report = completed.get(route.truck_id);
    const subline = report
      ? `${formatNumber(report.distance_km, 1)} km · ${formatNumber(report.minutes, 1)} min`
      : `${route.stops.length} scheduled stops`;
    return `<article class="route-card"><header><strong>${escapeHtml(route.truck_id)}</strong><span>${subline}</span></header><div class="stop-chain">${routeMarkup(route, simulationRoutes.length > 0)}</div></article>`;
  }).join("");
}

function mapProjection(scenario) {
  const nodes = scenario.nodes.length ? scenario.nodes : scenario.places;
  const xs = nodes.map((node) => node.x_km);
  const ys = nodes.map((node) => node.y_km);
  const minX = Math.min(...xs), maxX = Math.max(...xs);
  const minY = Math.min(...ys), maxY = Math.max(...ys);
  const rangeX = Math.max(1, maxX - minX), rangeY = Math.max(1, maxY - minY);
  return (x, y) => ({
    x: 75 + ((x - minX) / rangeX) * 650,
    y: 55 + ((maxY - y) / rangeY) * 390,
  });
}

function renderMap() {
  const scenario = snapshot.scenario;
  const simulation = snapshot.simulation;
  const svg = $("network-map");
  const project = mapProjection(scenario);
  const nodeById = new Map(scenario.nodes.map((node) => [node.id, node]));
  const placeById = new Map(scenario.places.map((place) => [place.id, place]));
  const blocked = new Set(simulation.blocked_edges || []);
  const traffic = simulation.traffic_multipliers || {};
  const pointFor = (id) => {
    const item = nodeById.get(id) || placeById.get(id);
    return item ? project(item.x_km, item.y_km) : null;
  };

  const paths = (simulation.paths || []).map((path) => {
    const points = path.place_ids.map(pointFor).filter(Boolean);
    if (points.length < 2) return "";
    return `<polyline class="route-path${path.active ? " active" : ""}" points="${points.map((point) => `${point.x},${point.y}`).join(" ")}"/>`;
  }).join("");

  const roads = scenario.edges.map((edge) => {
    const from = pointFor(edge.from_node), to = pointFor(edge.to_node);
    if (!from || !to) return "";
    const classes = ["road-group", blocked.has(edge.id) ? "blocked" : "", traffic[edge.id] > 1 ? "congested" : "", $("edge-select").value === edge.id ? "selected" : ""].join(" ");
    const midX = (from.x + to.x) / 2, midY = (from.y + to.y) / 2;
    const cross = blocked.has(edge.id) ? `<path class="blocked-cross" d="M${midX - 5},${midY - 5} L${midX + 5},${midY + 5} M${midX - 5},${midY + 5} L${midX + 5},${midY - 5}"/>` : "";
    return `<g class="${classes}" data-edge="${escapeHtml(edge.id)}"><title>${escapeHtml(edge.id)} · ${formatNumber(edge.distance_km, 1)} km · ${formatNumber(edge.base_travel_minutes, 1)} base min</title><line class="road" x1="${from.x}" y1="${from.y}" x2="${to.x}" y2="${to.y}"/><line class="road-hit" x1="${from.x}" y1="${from.y}" x2="${to.x}" y2="${to.y}"/><text class="road-label" x="${midX + 5}" y="${midY - 5}">${escapeHtml(edge.id)}${traffic[edge.id] ? ` ${traffic[edge.id]}×` : ""}</text>${cross}</g>`;
  }).join("");

  const runtimeStations = new Map((simulation.stations || []).map((station) => [station.id, station]));
  const stations = scenario.stations.map((spec) => {
    const station = runtimeStations.get(spec.id) || {...spec, collected: 0, deficit: Math.max(0, spec.target - spec.available)};
    const place = placeById.get(spec.place_id);
    const point = project(place.x_km, place.y_km);
    const stateClass = station.deficit > 0 ? "deficit" : station.available > station.target ? "surplus" : "complete";
    return `<g class="station ${stateClass}"><title>${escapeHtml(spec.id)} · available ${station.available} · target ${station.target} · low battery ${station.low_battery}</title><circle class="station-ring" cx="${point.x}" cy="${point.y}" r="13"/><circle class="station-core" cx="${point.x}" cy="${point.y}" r="4"/><text class="station-label" x="${point.x + 19}" y="${point.y - 2}">${escapeHtml(spec.id)}</text><text class="station-stock" x="${point.x + 19}" y="${point.y + 12}">${station.available}/${station.target} ready · ${station.low_battery} low</text></g>`;
  }).join("");

  const depotPlace = placeById.get(scenario.depot_place_id);
  const depotPoint = project(depotPlace.x_km, depotPlace.y_km);
  const depot = `<rect class="depot" x="${depotPoint.x - 11}" y="${depotPoint.y - 11}" width="22" height="22"/><path class="depot" d="M${depotPoint.x - 6},${depotPoint.y} h12 M${depotPoint.x},${depotPoint.y - 6} v12"/><text class="depot-label" x="${depotPoint.x - 23}" y="${depotPoint.y + 29}">DEPOT</text>`;

  const runtimeTrucks = simulation.trucks || [];
  const trucks = runtimeTrucks.map((truck, index) => {
    const place = placeById.get(truck.place_id);
    if (!place) return "";
    const point = project(place.x_km, place.y_km);
    const y = point.y - 25 - index * 17;
    return `<g><title>${escapeHtml(truck.id)} · load ${truck.load_ready + truck.load_low}/${truck.capacity} · ${escapeHtml(truck.status)}</title><rect class="truck-body" x="${point.x - 12}" y="${y - 9}" width="24" height="15" rx="2"/><text class="truck-text" x="${point.x - 8}" y="${y + 2}">${escapeHtml(truck.id.split("_").pop().slice(0, 2).toUpperCase())}</text><text class="truck-load" x="${point.x + 16}" y="${y + 2}">${truck.load_ready + truck.load_low}/${truck.capacity}</text></g>`;
  }).join("");

  svg.setAttribute("viewBox", "0 0 800 520");
  svg.innerHTML = `${roads}${paths}${depot}${stations}${trucks}`;
  svg.querySelectorAll("[data-edge]").forEach((element) => {
    element.addEventListener("click", () => {
      $("edge-select").value = element.dataset.edge;
      renderMap();
    });
  });
  $("map-empty").style.display = "none";
}

function render() {
  if (!snapshot) return;
  const scenario = snapshot.scenario;
  const simulation = snapshot.simulation;
  $("scenario-name").textContent = scenario.id.replaceAll("_", " ");
  $("period").textContent = scenario.period.toUpperCase();
  $("station-count").textContent = scenario.stations.length;
  $("fleet-count").textContent = `${scenario.trucks.length} vans`;
  $("edge-count").textContent = `${scenario.edges.length} edges`;
  $("map-caption").textContent = `${scenario.nodes.length} nodes · ${scenario.edges.length} weighted segments`;
  $("revision").textContent = simulation.network_revision || 0;
  const status = simulation.status === "idle" && snapshot.solution ? "PLAN READY" : simulation.status.toUpperCase();
  $("system-status").textContent = status;
  $("status-pulse").style.background = simulation.status === "stuck" ? "var(--red)" : simulation.status === "completed" ? "var(--green)" : "var(--cyan)";

  if (loadedScenarioId !== scenario.id) {
    const select = $("edge-select");
    select.innerHTML = '<option value="">Select an edge</option>' + scenario.edges.map((edge) => `<option value="${escapeHtml(edge.id)}">${escapeHtml(edge.id)} · ${escapeHtml(edge.from_node)} ↔ ${escapeHtml(edge.to_node)}</option>`).join("");
    loadedScenarioId = scenario.id;
  }
  renderMap();
  renderMetrics();
  renderEvents(simulation.events || []);
  renderRoutes();
  $("auto-button").textContent = autoTimer ? "Pause" : "Run live";
}

async function loadState() {
  try {
    snapshot = await request("/api/simulation/state");
    render();
  } catch (error) {
    $("system-status").textContent = "OFFLINE";
    $("map-empty").textContent = "START THE PYTHON SERVER TO RUN THE LIVE DEMO";
    showToast(error.message, true);
  }
}

$("solve-button").addEventListener("click", () => operate("/api/solve", {}, "Feasible plan generated"));
$("start-button").addEventListener("click", () => operate("/api/simulation/start", {}, "Simulation ready"));
$("step-button").addEventListener("click", () => operate("/api/simulation/step"));
$("reset-button").addEventListener("click", () => {
  clearInterval(autoTimer); autoTimer = null;
  operate("/api/simulation/reset", {}, "Operation reset");
});
$("auto-button").addEventListener("click", () => {
  if (autoTimer) {
    clearInterval(autoTimer); autoTimer = null; render();
    return;
  }
  autoTimer = setInterval(async () => {
    if (busy) return;
    await operate("/api/simulation/step");
    if (["completed", "stuck"].includes(snapshot?.simulation?.status)) {
      clearInterval(autoTimer); autoTimer = null; render();
    }
  }, 650);
  render();
});
$("block-button").addEventListener("click", () => {
  const edgeId = $("edge-select").value;
  if (!edgeId) return showToast("Select a road segment first", true);
  operate("/api/simulation/block-edge", {edge_id: edgeId}, `Road ${edgeId} blocked`);
});
$("unblock-button").addEventListener("click", () => {
  const edgeId = $("edge-select").value;
  if (!edgeId) return showToast("Select a road segment first", true);
  operate("/api/simulation/unblock-edge", {edge_id: edgeId}, `Road ${edgeId} reopened`);
});
$("traffic-button").addEventListener("click", () => {
  const edgeId = $("edge-select").value;
  if (!edgeId) return showToast("Select a road segment first", true);
  operate("/api/simulation/change-traffic", {edge_id: edgeId, multiplier: Number($("traffic-select").value)}, "Traffic multiplier applied");
});
$("edge-select").addEventListener("change", () => { if (snapshot) renderMap(); });
document.addEventListener("keydown", (event) => {
  if (["SELECT", "INPUT", "TEXTAREA", "BUTTON"].includes(document.activeElement?.tagName)) return;
  if (event.key.toLowerCase() === "s") $("solve-button").click();
  if (event.key === "Enter") $("start-button").click();
});

if ("serviceWorker" in navigator && location.protocol.startsWith("http")) {
  window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));
}

loadState();
