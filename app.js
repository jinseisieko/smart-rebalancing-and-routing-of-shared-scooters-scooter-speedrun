"use strict";

const $ = (id) => document.getElementById(id);
const actionButtons = ["day-button", "solve-button", "start-button", "step-button", "auto-button", "reset-button", "block-button", "unblock-button", "traffic-button"];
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
  if (!value && snapshot) $("day-button").disabled = !snapshot.scenario.supports_full_day;
}

function stopAuto() {
  clearInterval(autoTimer);
  autoTimer = null;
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

function renderDay() {
  const simulation = snapshot.simulation;
  const dayMode = simulation.mode === "day";
  const supported = Boolean(snapshot.scenario.supports_full_day);
  $("day-timeline").style.display = supported || dayMode ? "" : "none";
  $("day-button").disabled = busy || !supported;
  $("day-button").querySelector("span").textContent = dayMode ? "Restart full day" : "Start full day";

  const metrics = simulation.day_metrics || {};
  $("day-distance").textContent = `${formatNumber(metrics.total_distance_km || 0, 1)} km`;
  $("day-time").textContent = `${formatNumber(metrics.total_vehicle_minutes || 0, 1)} min`;
  $("day-parallel-time").textContent = `${formatNumber(metrics.parallel_minutes || 0, 1)} min`;
  $("day-charged").textContent = metrics.charged_scooters || 0;
  $("day-progress").textContent = `${metrics.completed_periods || 0} / 4`;
  $("day-clock").textContent = dayMode ? simulation.clock : "07:00";

  const phaseText = {
    rebalancing: `${simulation.period_label || "Morning"} rebalancing in progress`,
    period_completed: `${simulation.period_label} complete · next step applies demand`,
    day_completed: "Day complete · next morning is ready",
    stuck: "Route interrupted · reopen a road to continue",
    demand_blocked: "Demand exceeds available stock",
  };
  $("day-phase").textContent = dayMode
    ? (phaseText[simulation.phase] || "Full-day operation")
    : "Ready for morning preparation";

  const periods = simulation.periods || [];
  document.querySelectorAll(".period-item").forEach((element) => {
    const period = periods.find((item) => item.id === element.dataset.period);
    const status = period?.status || (element.dataset.period === snapshot.scenario.period ? "current" : "upcoming");
    element.className = `period-item ${status}`;
    const metric = element.querySelector("[data-period-metric]");
    if (period?.metrics) {
      metric.textContent = `${formatNumber(period.metrics.total_distance_km, 1)} km · ${period.metrics.unmet_target} unmet`;
    } else if (period?.demand) {
      metric.textContent = `${period.demand.rentals} customer trips`;
    } else if (!dayMode) {
      metric.textContent = status === "current" ? "Ready" : "Pending";
    } else {
      metric.textContent = status === "current" ? "In progress" : "Pending";
    }
  });

  $("metric-unmet-label").textContent = dayMode ? "SLOT UNMET TARGET" : "UNMET TARGET";
  $("metric-collection-label").textContent = dayMode ? "SLOT COLLECTION" : "COLLECTION";
  $("metric-distance-label").textContent = dayMode ? "SLOT DISTANCE" : "TOTAL DISTANCE";
  $("metric-makespan-label").textContent = dayMode ? "SLOT MAKESPAN" : "MAKESPAN";
}

function renderEvents(events) {
  $("event-count").textContent = `${events.length} event${events.length === 1 ? "" : "s"}`;
  if (!events.length) {
    $("event-log").innerHTML = '<li class="quiet">No operational events yet.</li>';
    return;
  }
  $("event-log").innerHTML = [...events].reverse().map((event) => {
    let className = "";
    if (["route_replanned", "demand_applied", "period_started"].includes(event.kind)) className = "replan";
    if (event.kind.includes("blocked") || event.kind.includes("stuck")) className = "incident";
    if (["route_completed", "period_completed", "charging_completed", "day_completed"].includes(event.kind)) className = "success";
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

function pathLegsMarkup(paths) {
  if (!paths.length) return "";
  const legs = paths.map((path) => {
    const roads = (path.edge_ids || []).join(" → ") || "Direct Euclidean path";
    const active = path.active ? " · active" : "";
    return `<li><b>${escapeHtml(path.origin_place_id)} → ${escapeHtml(path.destination_place_id)}</b><span>${formatNumber(path.distance_km, 1)} km · ${formatNumber(path.travel_minutes, 1)} min${active}</span><small>${escapeHtml(roads)}</small></li>`;
  }).join("");
  return `<details class="path-legs"><summary>Path legs (${paths.length})</summary><ol>${legs}</ol></details>`;
}

function renderRoutes() {
  const simulationRoutes = snapshot?.simulation?.routes || [];
  const simulationPaths = snapshot?.simulation?.paths || [];
  const solutionRoutes = snapshot?.solution?.solution?.routes || [];
  const routes = simulationRoutes.length ? simulationRoutes : solutionRoutes;
  if (!routes.length) {
    $("route-list").innerHTML = '<div class="empty-state">Solve the scenario to generate allocation plans and van route sheets.</div>';
    return;
  }
  const completed = new Map((snapshot?.solution?.routes || []).map((route) => [route.truck_id, route]));
  $("route-list").innerHTML = routes.map((route) => {
    const report = completed.get(route.truck_id);
    const subline = simulationRoutes.length
      ? `${formatNumber(route.distance_km, 1)} km · ${formatNumber(route.minutes, 1)} min · ${escapeHtml(route.status)}`
      : report
        ? `${formatNumber(report.distance_km, 1)} km · ${formatNumber(report.minutes, 1)} min`
        : `${route.stops.length} scheduled stops`;
    const paths = simulationRoutes.length
      ? simulationPaths.filter((path) => path.truck_id === route.truck_id)
      : report?.paths || [];
    return `<article class="route-card"><header><strong>${escapeHtml(route.truck_id)}</strong><span>${subline}</span></header><div class="stop-chain">${routeMarkup(route, simulationRoutes.length > 0)}</div>${pathLegsMarkup(paths)}</article>`;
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
    const polyline = `<polyline class="route-path${path.active ? " active" : ""}" points="${points.map((point) => `${point.x},${point.y}`).join(" ")}"/>`;
    if (!path.active) return polyline;
    const arrows = points.slice(1).map((to, index) => {
      const from = points[index];
      const dx = to.x - from.x, dy = to.y - from.y;
      if (Math.hypot(dx, dy) < 24) return "";
      const midX = (from.x + to.x) / 2, midY = (from.y + to.y) / 2;
      const angle = Math.atan2(dy, dx) * 180 / Math.PI;
      return `<path class="direction-arrow" data-from="${escapeHtml(path.place_ids[index])}" data-to="${escapeHtml(path.place_ids[index + 1])}" d="M-5,-4 L6,0 L-5,4 Z" transform="translate(${midX} ${midY}) rotate(${angle})"/>`;
    }).join("");
    return `${polyline}<g class="direction-arrows" aria-hidden="true">${arrows}</g>`;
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
  const dayMode = simulation.mode === "day";
  $("scenario-name").textContent = scenario.id.replaceAll("_", " ");
  $("period").textContent = dayMode
    ? simulation.phase === "day_completed"
      ? `Next morning · ${simulation.clock}`
      : `${simulation.period_label} · ${simulation.clock}`
    : scenario.period.toUpperCase();
  $("station-count").textContent = scenario.stations.length;
  $("fleet-count").textContent = `${scenario.trucks.length} vans`;
  $("edge-count").textContent = `${scenario.edges.length} edges`;
  $("map-caption").textContent = dayMode
    ? simulation.phase === "day_completed"
      ? `Next-morning stock · ${scenario.nodes.length} nodes · ${scenario.edges.length} weighted segments`
      : `${simulation.period_label} traffic · ${scenario.nodes.length} nodes · ${scenario.edges.length} weighted segments`
    : `${scenario.nodes.length} nodes · ${scenario.edges.length} weighted segments`;
  $("revision").textContent = simulation.network_revision || 0;
  let status = simulation.status === "idle" && snapshot.solution ? "PLAN READY" : simulation.status.toUpperCase();
  if (dayMode && simulation.phase === "period_completed") status = "SLOT COMPLETE";
  if (dayMode && simulation.phase === "day_completed") status = "DAY COMPLETE";
  $("system-status").textContent = status;
  $("status-pulse").style.background = simulation.status === "stuck" ? "var(--red)" : simulation.status === "completed" ? "var(--green)" : "var(--cyan)";

  if (loadedScenarioId !== scenario.id) {
    const select = $("edge-select");
    select.innerHTML = '<option value="">Select an edge</option>' + scenario.edges.map((edge) => `<option value="${escapeHtml(edge.id)}">${escapeHtml(edge.id)} · ${escapeHtml(edge.from_node)} ↔ ${escapeHtml(edge.to_node)}</option>`).join("");
    loadedScenarioId = scenario.id;
  }
  renderMap();
  renderMetrics();
  renderDay();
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

$("day-button").addEventListener("click", () => {
  stopAuto();
  operate("/api/simulation/start-day", {}, "Full operating day started");
});
$("solve-button").addEventListener("click", () => {
  stopAuto();
  operate("/api/solve", {}, "Feasible plan generated");
});
$("start-button").addEventListener("click", () => {
  stopAuto();
  operate("/api/simulation/start", {}, "Single-slot simulation ready");
});
$("step-button").addEventListener("click", () => operate("/api/simulation/step"));
$("reset-button").addEventListener("click", () => {
  stopAuto();
  operate("/api/simulation/reset", {}, "Operation reset");
});
$("auto-button").addEventListener("click", () => {
  if (autoTimer) {
    stopAuto(); render();
    return;
  }
  autoTimer = setInterval(async () => {
    if (busy) return;
    await operate("/api/simulation/step");
    if (["completed", "stuck"].includes(snapshot?.simulation?.status)) {
      stopAuto(); render();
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
  if (event.key.toLowerCase() === "d") $("day-button").click();
  if (event.key.toLowerCase() === "s") $("solve-button").click();
  if (event.key === "Enter") $("start-button").click();
});

if ("serviceWorker" in navigator && location.protocol.startsWith("http")) {
  window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));
}

loadState();
