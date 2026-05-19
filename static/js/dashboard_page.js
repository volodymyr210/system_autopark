function normalizeTelemetryEntry(entry) {
  const telemetry = entry.telemetry || entry;
  const vehicle = entry.vehicle || state.vehicles.find((item) => item.id === telemetry?.vehicle_id);
  if (!telemetry || !telemetry.timestamp) return null;

  return {
    vehicle_id: telemetry.vehicle_id ?? vehicle?.id ?? null,
    timestamp: telemetry.timestamp,
    registration_number: telemetry.vehicle_registration || vehicle?.registration_number || `#${telemetry.vehicle_id}`,
    speed_kmh: telemetry.speed_kmh ?? 0,
    energy_display: formatEnergyValue(telemetry, vehicle?.fuel_type),
    latitude: telemetry.latitude,
    longitude: telemetry.longitude,
    event_type: telemetry.event_type || "telemetry",
  };
}

function latestTelemetryItems(items = []) {
  const latestByVehicle = new Map();

  items.filter(Boolean).forEach((item) => {
    const key = String(item.vehicle_id ?? item.registration_number ?? item.timestamp);
    const existing = latestByVehicle.get(key);
    if (!existing || new Date(item.timestamp).getTime() >= new Date(existing.timestamp).getTime()) {
      latestByVehicle.set(key, item);
    }
  });

  return [...latestByVehicle.values()].sort(
    (left, right) => new Date(right.timestamp).getTime() - new Date(left.timestamp).getTime()
  );
}

function telemetryRowKey(item) {
  return String(item.vehicle_id ?? item.registration_number ?? item.timestamp);
}

function visibleTelemetryFeed() {
  const searchValue = document.getElementById("telemetry-search")?.value?.trim().toUpperCase() || "";
  const merged = latestTelemetryItems([...state.telemetryFeed, ...state.persistedTelemetryFeed]);
  const sorted = merged.sort((left, right) => {
    const leftKey = (left.registration_number || "").toUpperCase();
    const rightKey = (right.registration_number || "").toUpperCase();
    if (leftKey === rightKey) {
      return Number(left.vehicle_id || 0) - Number(right.vehicle_id || 0);
    }
    return leftKey.localeCompare(rightKey, "uk");
  });

  if (!searchValue) {
    return sorted.slice(0, 50);
  }

  return sorted
    .filter((item) => (item.registration_number || "").toUpperCase().includes(searchValue))
    .slice(0, 50);
}

function mergeTelemetryEntries(items = []) {
  const normalized = items.map((item) => normalizeTelemetryEntry(item)).filter(Boolean);
  state.telemetryFeed = latestTelemetryItems([...normalized, ...state.telemetryFeed]).slice(0, 50);
}

function appendStream(entry) {
  const normalized = normalizeTelemetryEntry(entry);
  if (!normalized) return;

  state.telemetryFeed = latestTelemetryItems([normalized, ...state.telemetryFeed]).slice(0, 50);
  scheduleTelemetryTableRender();
}

function scheduleTelemetryTableRender(force = false) {
  if (force) {
    if (state.telemetryRenderTimer) {
      window.clearTimeout(state.telemetryRenderTimer);
      state.telemetryRenderTimer = null;
    }
    renderTelemetryTable();
    return;
  }

  if (state.telemetryRenderTimer) return;
  state.telemetryRenderTimer = window.setTimeout(() => {
    state.telemetryRenderTimer = null;
    renderTelemetryTable();
  }, 250);
}

function renderTelemetryRow(row, item) {
  if (row.children.length !== 5) {
    row.replaceChildren(...Array.from({ length: 5 }, () => document.createElement("td")));
  }

  row.children[0].textContent = formatDateTime(item.timestamp);
  row.children[1].textContent = item.registration_number;
  row.children[2].textContent = `${item.speed_kmh} км/год`;
  row.children[3].textContent = item.energy_display;
  row.children[4].textContent = formatCoordinates(item.latitude, item.longitude);
}

function renderTelemetryTable() {
  const body = document.getElementById("telemetry-table-body");
  if (!body) return;

  const items = visibleTelemetryFeed();
  state.telemetryLastRenderedAt = Date.now();

  if (!items.length) {
    const emptyRow = document.createElement("tr");
    const emptyCell = document.createElement("td");
    emptyCell.colSpan = 5;
    emptyCell.textContent = "Телеметричні записи ще не надходили.";
    emptyRow.appendChild(emptyCell);
    body.replaceChildren(emptyRow);
    return;
  }

  const existingRows = new Map(
    Array.from(body.querySelectorAll("tr[data-telemetry-key]")).map((row) => [row.dataset.telemetryKey, row])
  );
  const fragment = document.createDocumentFragment();

  items.forEach((item) => {
    const key = telemetryRowKey(item);
    const row = existingRows.get(key) || document.createElement("tr");
    row.dataset.telemetryKey = key;
    renderTelemetryRow(row, item);
    fragment.appendChild(row);
    existingRows.delete(key);
  });

  body.replaceChildren(fragment);
}

function renderOverview(data) {
  const cards = document.getElementById("overview-cards");
  if (!cards) return;
  const activeVehicleCount = new Set(
    state.routes
      .filter((route) => route.status === "in_progress" && route.vehicle_id != null)
      .map((route) => Number(route.vehicle_id))
  ).size;
  const items = [
    ["Транспорт", data.vehicle_count],
    ["Активні авто", state.routes.length ? activeVehicleCount : (data.active_vehicle_count || 0)],
    ["Маршрути", data.active_route_count],
    ["Порушення", data.driver_alerts?.length || 0],
    ["ТО до уваги", data.maintenance_reminders?.length || 0],
  ];
  cards.innerHTML = items.map(([label, value]) => `
    <div class="metric-card">
      <span>${label}</span>
      <strong>${value}</strong>
    </div>
  `).join("");
}

function renderSimpleList(targetId, items, renderer, emptyText) {
  const list = document.getElementById(targetId);
  if (!list) return;
  list.innerHTML = items.length ? items.map(renderer).join("") : `<div class="list-row"><small>${emptyText}</small></div>`;
}

function renderRoadAlerts() {
  renderSimpleList(
    "road-alerts-list",
    state.roadAlerts,
    (item) => `
      <div class="list-row road-alert-row">
        <div class="row-head">
          <strong>${item.title}</strong>
          <span class="status-pill ${item.status === "closed" ? "error" : "warning"}">${roadAlertStatusLabel(item.status)}</span>
        </div>
        <small>${item.region || item.location_hint || "Офіційне повідомлення"}</small>
        ${item.roads?.length ? `<small>Дороги: ${item.roads.join(", ")}</small>` : ""}
        ${item.detour ? `<small>Об'їзд: ${item.detour}</small>` : ""}
        ${item.url ? `<small><a class="inline-link" href="${item.url}" target="_blank" rel="noreferrer">Джерело</a></small>` : ""}
      </div>
    `,
    "Офіційних повідомлень про перекриття або обмеження не знайдено."
  );
}

async function updateIncidentStatus(incidentId, action) {
  const endpoint = action === "resolve"
    ? `/api/incidents/${incidentId}/resolve`
    : `/api/incidents/${incidentId}/acknowledge`;
  const response = await api(endpoint, { method: "POST" });
  const incoming = response.incident;
  const existingIndex = state.incidents.findIndex((item) => item.id === incoming.id);
  if (incoming.status === "resolved") {
    if (existingIndex >= 0) state.incidents.splice(existingIndex, 1);
  } else if (existingIndex >= 0) {
    state.incidents.splice(existingIndex, 1, incoming);
  } else {
    state.incidents.unshift(incoming);
  }
  renderEmergencyIncidents();
}

function renderEmergencyIncidents() {
  const target = document.getElementById("incidents-list");
  const count = document.getElementById("incident-count");
  if (!target || !count) return;

  count.textContent = String(state.incidents.length);
  target.innerHTML = state.incidents.length
    ? state.incidents.map((item) => `
      <div class="list-row incident-card" data-incident-id="${item.id}">
        <div class="row-head">
          <strong>${incidentTypeLabel(item.incident_type)}</strong>
          <span class="status-pill ${incidentSeverityClass(item.severity)}">${incidentStatusLabel(item.status)}</span>
        </div>
        <small>${item.driver_name || "Невідомий водій"} • ${item.vehicle_registration || "без авто"}</small>
        <small>${formatDateTime(item.created_at)}</small>
        ${item.message ? `<small>${item.message}</small>` : ""}
        ${item.latitude != null && item.longitude != null ? `<small>${formatCoordinates(item.latitude, item.longitude)}</small>` : ""}
        <div class="incident-actions">
          ${item.status === "new" ? `<button class="mini-btn ghost" type="button" data-incident-action="acknowledge" data-incident-id="${item.id}">Підтвердити</button>` : ""}
          ${item.status !== "resolved" ? `<button class="mini-btn ghost" type="button" data-incident-action="resolve" data-incident-id="${item.id}">Закрити</button>` : ""}
        </div>
      </div>
    `).join("")
    : "<div class='list-row'><small>Активних аварійних викликів немає.</small></div>";

  target.querySelectorAll("[data-incident-action]").forEach((button) => {
    button.addEventListener("click", async () => {
      try {
        await updateIncidentStatus(Number(button.dataset.incidentId), button.dataset.incidentAction);
      } catch (error) {
        const status = document.getElementById("dashboard-status");
        if (status) status.textContent = `Не вдалося оновити інцидент: ${error.message}`;
      }
    });
  });
}

function activeVehicleRoute(vehicleId) {
  const relatedRoutes = state.routes.filter((route) => Number(route.vehicle_id) === Number(vehicleId) && route.status !== "completed");
  return relatedRoutes.find((route) => route.status === "in_progress") || relatedRoutes[0] || null;
}

function vehicleIsInTrip(vehicleId) {
  return state.routes.some(
    (route) => Number(route.vehicle_id) === Number(vehicleId) && route.status === "in_progress",
  );
}

function vehicleStatusInfo(vehicle) {
  if (!vehicle) return { label: "-", className: "" };
  if (vehicle.status === "maintenance") {
    return { label: localizeEnum("vehicle_status", vehicle.status), className: "warning" };
  }
  if (vehicle.status === "offline") {
    return { label: localizeEnum("vehicle_status", vehicle.status), className: "inactive" };
  }
  if (vehicleIsInTrip(vehicle.id)) {
    return { label: "активний", className: "live" };
  }
  return { label: "не активний", className: "inactive" };
}

function renderVehicleCards() {
  const list = document.getElementById("vehicles-list");
  const count = document.getElementById("vehicle-count");
  if (!list || !count) return;
  if (document.activeElement && list.contains(document.activeElement)) {
    document.activeElement.blur();
  }
  const searchTerm = document.getElementById("dashboard-vehicle-search")?.value || "";
  const visibleVehicles = state.vehicles.filter((vehicle) =>
    matchesSearchTerm(
      [
        vehicle.registration_number,
        vehicle.model,
        localizeEnum("vehicle_category", vehicle.category),
        localizeEnum("vehicle_status", vehicle.status),
        vehicleStatusInfo(vehicle).label,
        vehicle.fuel_type,
      ],
      searchTerm,
    ),
  );
  count.textContent = visibleVehicles.length === state.vehicles.length
    ? String(state.vehicles.length)
    : `${visibleVehicles.length}/${state.vehicles.length}`;
  list.innerHTML = visibleVehicles.length
    ? visibleVehicles.map((vehicle) => {
      const telemetry = vehicle.latest_telemetry || {};
      const energy = formatEnergyValue(telemetry, vehicle.fuel_type);
      const speed = Number(telemetry.speed_kmh ?? 0).toFixed(1);
    const activeRoute = activeVehicleRoute(vehicle.id);
    const status = vehicleStatusInfo(vehicle);
    return `
      <article class="vehicle-card">
        <div class="vehicle-header">
          <strong>${vehicle.registration_number}</strong>
          <span class="status-pill ${status.className}">${status.label}</span>
        </div>
        <div class="vehicle-meta">
          <small>${vehicle.model} - ${vehicle.category}</small>
          <small><span class="vehicle-meta-label">Швидкість</span> ${speed} км/год</small>
          <small><span class="vehicle-meta-label">Паливо / заряд</span> ${energy}</small>
        </div>
        <div class="vehicle-card-actions">
          <button class="mini-btn ghost" type="button" data-focus-vehicle="${vehicle.id}">Фокус</button>
          ${activeRoute ? `<button class="mini-btn ghost" type="button" data-show-vehicle-route="${activeRoute.id}">Маршрут</button>` : ""}
        </div>
      </article>
    `;
    }).join("")
    : `<div class="list-row"><small>За вашим запитом транспорт не знайдено.</small></div>`;

  list.querySelectorAll("[data-focus-vehicle]").forEach((button) => {
    button.addEventListener("mousedown", (event) => {
      event.preventDefault();
    });
    button.addEventListener("click", () => {
      focusVehicle(Number(button.dataset.focusVehicle));
      button.blur();
    });
  });

  list.querySelectorAll("[data-show-vehicle-route]").forEach((button) => {
    button.addEventListener("click", async () => {
      await toggleRoute(Number(button.dataset.showVehicleRoute));
    });
  });
}

function ensureMap() {
  if (state.map || !document.getElementById("map")) return;
  state.map = new maplibregl.Map({
    container: "map",
    style: {
      version: 8,
      sources: {
        osm: {
          type: "raster",
          tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
          tileSize: 256,
          attribution: "© учасники OpenStreetMap",
        },
      },
      layers: [{ id: "osm", type: "raster", source: "osm" }],
    },
    center: [30.5234, 50.4501],
    zoom: 12,
  });
  state.map.addControl(new maplibregl.NavigationControl(), "top-right");
}

function updateMarker(vehicle) {
  if (!state.map || vehicle.current_longitude == null || vehicle.current_latitude == null) return;
  const activeRoute = activeVehicleRoute(vehicle.id);
  const markerColor = vehicleIsInTrip(vehicle.id) ? "#0d7c6d" : "#8a97a3";
  const status = vehicleStatusInfo(vehicle);
  const routeButton = activeRoute
    ? `<div class="popup-actions"><button class="mini-btn ghost" type="button" onclick="window.dashboardShowRoute(${activeRoute.id})">Маршрут</button></div>`
    : "";

  const popupHtml = `
    <strong>${vehicle.registration_number}</strong><br>
    ${vehicle.model}<br>
    Статус: ${status.label}<br>
    Паливо / заряд: ${formatEnergyValue(vehicle.latest_telemetry || {}, vehicle.fuel_type)}
    ${routeButton}
  `;

  let marker = state.markers.get(vehicle.id);
  if (!marker || marker.__fleetColor !== markerColor) {
    marker?.remove();
    marker = new maplibregl.Marker({ color: markerColor })
      .setLngLat([vehicle.current_longitude, vehicle.current_latitude])
      .setPopup(new maplibregl.Popup({ offset: 20, closeButton: false }).setHTML(popupHtml))
      .addTo(state.map);
    marker.__fleetColor = markerColor;
    state.markers.set(vehicle.id, marker);
  } else {
    marker.setLngLat([vehicle.current_longitude, vehicle.current_latitude]);
    marker.getPopup().setHTML(popupHtml);
  }
}

function routeWeatherTableText(assessment) {
  const summary = routeWeatherShort(assessment);
  const parts = String(summary)
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
  return parts.slice(0, 2).join(", ") || summary;
}

function focusVehicle(vehicleId) {
  const vehicle = state.vehicles.find((item) => item.id === vehicleId);
  if (!vehicle || !state.map || vehicle.current_longitude == null || vehicle.current_latitude == null) return;
  state.map.flyTo({ center: [vehicle.current_longitude, vehicle.current_latitude], zoom: 15, essential: true });
  const marker = state.markers.get(vehicle.id);
  if (marker?.getPopup() && !marker.getPopup().isOpen()) {
    marker.togglePopup();
  }
  const canvas = state.map.getCanvas?.();
  if (canvas && typeof canvas.blur === "function") {
    window.setTimeout(() => canvas.blur(), 0);
  }
}

window.dashboardShowRoute = async function dashboardShowRoute(routeId) {
  await toggleRoute(Number(routeId));
};

function renderChargingMarkers() {
  if (!state.map) return;
  const activeIds = new Set();

  state.chargingStations.forEach((station) => {
    activeIds.add(station.id);
    const popupHtml = `
      <strong>${station.name}</strong><br>
      Конектор: ${station.connector_type || "—"}<br>
      Потужність: ${station.power_kw ?? "-"} кВт<br>
      Статус: ${localizeEnum("charging_status", station.availability_status)}
    `;

    let marker = state.chargingMarkers.get(station.id);
    if (!marker) {
      const element = createMapMarkerElement("charging", {
        glyph: "&#9889;",
        title: station.name,
      });
      marker = new maplibregl.Marker({ element, anchor: "center" })
        .setLngLat([station.longitude, station.latitude])
        .setPopup(new maplibregl.Popup({ offset: 20, closeButton: false }).setHTML(popupHtml))
        .addTo(state.map);
      state.chargingMarkers.set(station.id, marker);
    } else {
      marker.setLngLat([station.longitude, station.latitude]);
      marker.getPopup().setHTML(popupHtml);
      marker.getElement().title = station.name;
    }
  });

  Array.from(state.chargingMarkers.entries()).forEach(([id, marker]) => {
    if (activeIds.has(id)) return;
    marker.remove();
    state.chargingMarkers.delete(id);
  });
}

function renderRoadAlertMarkers() {
  if (!state.map) return;
  const activeIds = new Set();

  state.roadAlerts
    .filter((alert) => alert.latitude != null && alert.longitude != null)
    .forEach((alert, index) => {
      const markerId = `${alert.url || alert.title || index}`;
      activeIds.add(markerId);
      const popupHtml = `
        <strong>${alert.title}</strong><br>
        ${roadAlertStatusLabel(alert.status)}<br>
        ${alert.region || alert.location_hint || "Офіційне повідомлення"}<br>
        ${alert.detour ? `Об'їзд: ${alert.detour}` : ""}
      `;

      let marker = state.roadAlertMarkers.get(markerId);
      if (!marker) {
        const element = createMapMarkerElement("road-alert", {
          glyph: "!",
          title: alert.title,
        });
        marker = new maplibregl.Marker({ element, anchor: "center" })
          .setLngLat([alert.longitude, alert.latitude])
          .setPopup(new maplibregl.Popup({ offset: 20, closeButton: false }).setHTML(popupHtml))
          .addTo(state.map);
        state.roadAlertMarkers.set(markerId, marker);
      } else {
        marker.setLngLat([alert.longitude, alert.latitude]);
        marker.getPopup().setHTML(popupHtml);
        marker.getElement().title = alert.title;
      }
    });

  Array.from(state.roadAlertMarkers.entries()).forEach(([id, marker]) => {
    if (activeIds.has(id)) return;
    marker.remove();
    state.roadAlertMarkers.delete(id);
  });
}

function buildStraightRouteGeometry(route) {
  return [
    [route.start_longitude, route.start_latitude],
    [route.end_longitude, route.end_latitude],
  ];
}

function hasDetailedRouteGeometry(coordinates) {
  return Array.isArray(coordinates) && coordinates.length >= 3;
}

async function fetchRoadRouteGeometry(route) {
  const chargingGeometry = route.route_assessment?.energy_analysis?.route_geometry_coordinates;
  if (hasDetailedRouteGeometry(chargingGeometry)) {
    state.routeGeometryCache.set(route.id, chargingGeometry);
    return chargingGeometry;
  }

  if (hasDetailedRouteGeometry(route.geometry_coordinates)) {
    state.routeGeometryCache.set(route.id, route.geometry_coordinates);
    return route.geometry_coordinates;
  }

  if (state.routeGeometryCache.has(route.id)) {
    const cachedGeometry = state.routeGeometryCache.get(route.id);
    if (hasDetailedRouteGeometry(cachedGeometry)) {
      return cachedGeometry;
    }
  }

  const coordinates = `${route.start_longitude},${route.start_latitude};${route.end_longitude},${route.end_latitude}`;
  const url = `https://router.project-osrm.org/route/v1/driving/${coordinates}?overview=full&geometries=geojson`;

  try {
    const response = await fetch(url);
    if (!response.ok) throw new Error("Не вдалося побудувати геометрію маршруту");
    const payload = await response.json();
    const geometry = payload.routes?.[0]?.geometry?.coordinates;
    if (!hasDetailedRouteGeometry(geometry)) throw new Error("Сервіс не повернув геометрію маршруту");
    state.routeGeometryCache.set(route.id, geometry);
    return geometry;
  } catch (_) {
    const fallback = buildStraightRouteGeometry(route);
    state.routeGeometryCache.set(route.id, fallback);
    return fallback;
  }
}

function syncRoutesOnMap(coordinates = []) {
  if (!state.map || !state.map.isStyleLoaded()) return;

  const sourceId = "routes-source";
  const features = coordinates.length ? [{
    type: "Feature",
    properties: { id: state.activeRouteId },
    geometry: { type: "LineString", coordinates },
  }] : [];

  if (state.map.getSource(sourceId)) {
    state.map.getSource(sourceId).setData({ type: "FeatureCollection", features });
    syncRouteEndMarker(coordinates);
    return;
  }

  state.map.addSource(sourceId, {
    type: "geojson",
    data: { type: "FeatureCollection", features },
  });
  state.map.addLayer({
    id: "routes-outline",
    type: "line",
    source: sourceId,
    paint: { "line-color": "#ffffff", "line-width": 8, "line-opacity": 0.95 },
  });
  state.map.addLayer({
    id: "routes-line",
    type: "line",
    source: sourceId,
    paint: { "line-color": "#c28a1f", "line-width": 5, "line-opacity": 0.95 },
  });
  syncRouteEndMarker(coordinates);
}

function syncRouteEndMarker(coordinates = []) {
  if (!state.map) return;

  const endPoint = Array.isArray(coordinates) && coordinates.length ? coordinates[coordinates.length - 1] : null;
  if (!endPoint) {
    if (state.routeEndMarker) {
      state.routeEndMarker.remove();
      state.routeEndMarker = null;
    }
    return;
  }

  if (!state.routeEndMarker) {
    const element = createMapMarkerElement("route-end", {
      glyph: "Ф",
      title: "Кінцева точка маршруту",
    });
    state.routeEndMarker = new maplibregl.Marker({ element, anchor: "center" })
      .setLngLat(endPoint)
      .setPopup(new maplibregl.Popup({ offset: 20, closeButton: false }).setHTML("<strong>Кінцева точка маршруту</strong>"))
      .addTo(state.map);
    return;
  }

  state.routeEndMarker.setLngLat(endPoint);
}

async function toggleRoute(routeId) {
  const route = state.routes.find((item) => item.id === routeId);
  if (!route || !state.map) return;

  if (state.activeRouteId === routeId) {
    state.activeRouteId = null;
    syncRoutesOnMap([]);
    renderDashboardRoutes();
    return;
  }

  state.activeRouteId = routeId;
  const geometry = await fetchRoadRouteGeometry(route);
  syncRoutesOnMap(geometry);

  const bounds = new maplibregl.LngLatBounds();
  geometry.forEach((point) => bounds.extend(point));
  state.map.fitBounds(bounds, { padding: 80, maxZoom: 14 });
  renderDashboardRoutes();
}

async function adaptDashboardRoute(routeId) {
  try {
    await api(`/api/routes/${routeId}/adapt`, {
      method: "POST",
      body: JSON.stringify({}),
    });
    state.routeGeometryCache.delete(routeId);
    await refreshDashboard();
    const status = document.getElementById("dashboard-status");
    if (status) status.textContent = "Маршрут адаптовано від поточної позиції транспорту.";
  } catch (error) {
    const status = document.getElementById("dashboard-status");
    if (status) status.textContent = `Не вдалося адаптувати маршрут: ${error.message}`;
  }
}

function upsertVehicle(vehicle) {
  const index = state.vehicles.findIndex((item) => item.id === vehicle.id);
  if (index >= 0) state.vehicles[index] = vehicle;
  else state.vehicles.push(vehicle);
  renderVehicleCards();
  updateMarker(vehicle);
}

function syncRouteGeometryCache(nextRoutes = []) {
  const previousById = new Map(state.routes.map((route) => [route.id, route]));
  nextRoutes.forEach((route) => {
    const previous = previousById.get(route.id);
    if (!previous) return;
    const changed =
      previous.start_latitude !== route.start_latitude
      || previous.start_longitude !== route.start_longitude
      || previous.end_latitude !== route.end_latitude
      || previous.end_longitude !== route.end_longitude
      || previous.planned_distance_km !== route.planned_distance_km
      || JSON.stringify(previous.geometry_coordinates || []) !== JSON.stringify(route.geometry_coordinates || []);
    if (changed) {
      state.routeGeometryCache.delete(route.id);
    }
  });
}

function scheduleDashboardRefresh(delay = 700) {
  if (state.routeRefreshTimer) {
    window.clearTimeout(state.routeRefreshTimer);
  }
  state.routeRefreshTimer = window.setTimeout(async () => {
    state.routeRefreshTimer = null;
    try {
      await refreshDashboard();
    } catch (_) {
      // refreshDashboard updates status text itself
    }
  }, delay);
}

function syncDashboardFullscreenButton() {
  const button = document.getElementById("map-fullscreen-btn");
  const panel = document.querySelector(".map-panel");
  if (!button || !panel) return;
  button.textContent = document.fullscreenElement === panel ? "Згорнути" : "На весь екран";
}

async function toggleDashboardMapFullscreen() {
  const panel = document.querySelector(".map-panel");
  if (!panel) return;

  if (document.fullscreenElement === panel) {
    await document.exitFullscreen();
  } else {
    await panel.requestFullscreen();
  }
}

function renderDashboardRoutes() {
  const body = document.getElementById("routes-table-body");
  const count = document.getElementById("route-count");
  if (!body) return;
  const searchTerm = document.getElementById("route-search")?.value || "";
  const visibleRoutes = state.routes.filter((route) =>
    matchesSearchTerm(
      [
        route.name,
        route.vehicle_registration,
        route.driver_name,
        route.origin_name,
        route.destination_name,
        localizeEnum("route_status", route.status),
        route.route_weather_label,
        route.route_risk_label,
        route.route_assessment?.energy_summary_short,
        route.route_assessment?.energy_analysis?.charging_stop_station?.name,
      ],
      searchTerm,
    ),
  );
  body.innerHTML = visibleRoutes.length ? visibleRoutes.map((route) => {
    const vehicle = state.vehicles.find((item) => item.id === route.vehicle_id);
    const vehicleLabel = route.vehicle_registration || vehicle?.registration_number || `#${route.vehicle_id}`;
    const assessment = route.route_assessment || {};
    const risk = routeRiskInfo(assessment);
    return `
      <tr>
        <td>${route.name}</td>
        <td><span class="route-vehicle">${vehicleLabel}</span></td>
        <td>${route.origin_name} -> ${route.destination_name}</td>
        <td>${routeWeatherTableText(assessment)}</td>
        <td><span class="status-pill ${risk.className}">${risk.label}</span></td>
        <td>${localizeEnum("route_status", route.status)}</td>
        <td>
          <div class="table-actions">
            <button class="mini-btn ghost route-focus-btn" type="button" data-focus-route="${route.id}">
              ${state.activeRouteId === route.id ? "Сховати" : "На карті"}
            </button>
          </div>
        </td>
      </tr>
    `;
  }).join("") : `
    <tr>
      <td colspan="7">За вашим запитом маршрути не знайдено.</td>
    </tr>
  `;
  if (count) {
    count.textContent = visibleRoutes.length === state.routes.length
      ? String(state.routes.length)
      : `${visibleRoutes.length}/${state.routes.length}`;
  }

  body.querySelectorAll("[data-focus-route]").forEach((button) => {
    button.addEventListener("click", async () => {
      await toggleRoute(Number(button.dataset.focusRoute));
    });
  });
}

function stopLiveFallback() {
  if (!state.liveFallbackTimer) return;
  window.clearInterval(state.liveFallbackTimer);
  state.liveFallbackTimer = null;
}

function startLiveFallback() {
  if (state.liveFallbackTimer) return;
  state.liveFallbackTimer = window.setInterval(async () => {
    try {
      await refreshDashboard();
    } catch (_) {
      // Status text is already updated.
    }
  }, 2500);
}

function syncDashboardMapState() {
  if (!state.map) return;

  const applyMapState = () => {
    state.vehicles.forEach(updateMarker);
    renderChargingMarkers();
    renderRoadAlertMarkers();
    if (state.activeRouteId) {
      const activeRoute = state.routes.find((route) => route.id === state.activeRouteId);
      if (activeRoute) {
        fetchRoadRouteGeometry(activeRoute).then((geometry) => syncRoutesOnMap(geometry));
        return;
      }
    }
    syncRoutesOnMap([]);
  };

  if (state.map.isStyleLoaded()) {
    applyMapState();
    return;
  }

  state.map.once("idle", applyMapState);
}

function setupSocket() {
  if (state.socket || !document.getElementById("dashboard-status")) return;
  state.socket = io("/fleet", { auth: { token: state.token } });
  state.socket.on("connect", () => {
    document.getElementById("dashboard-status").textContent = "Підключено до каналу оновлень.";
    stopLiveFallback();
    state.socket.emit("request_snapshot");
  });
  state.socket.on("fleet_snapshot", (vehicles) => {
    vehicles.forEach(upsertVehicle);
    if (!state.telemetryFeed.length) {
      state.telemetryFeed = vehicles
        .filter((vehicle) => vehicle.latest_telemetry)
        .map((vehicle) => normalizeTelemetryEntry({ vehicle, telemetry: vehicle.latest_telemetry }))
        .filter(Boolean)
        .slice(0, 24);
      scheduleTelemetryTableRender(true);
    }
  });
  state.socket.on("telemetry_update", (payload) => {
    appendStream(payload);
    if (payload.vehicle) upsertVehicle(payload.vehicle);
    const eventType = payload?.telemetry?.event_type;
    const routeId = payload?.telemetry?.route_id;
    if (eventType === "auto_reroute" && routeId != null) {
      state.routeGeometryCache.delete(Number(routeId));
      scheduleDashboardRefresh(350);
    }
  });
  state.socket.on("incident_update", ({ incident }) => {
    if (!incident) return;
    const existingIndex = state.incidents.findIndex((item) => item.id === incident.id);
    if (incident.status === "resolved") {
      if (existingIndex >= 0) state.incidents.splice(existingIndex, 1);
    } else if (existingIndex >= 0) {
      state.incidents.splice(existingIndex, 1, incident);
    } else {
      state.incidents.unshift(incident);
    }
    state.incidents = state.incidents
      .filter((item) => item.status !== "resolved")
      .sort((left, right) => new Date(right.created_at).getTime() - new Date(left.created_at).getTime())
      .slice(0, 20);
    renderEmergencyIncidents();
  });
  state.socket.on("disconnect", () => {
    document.getElementById("dashboard-status").textContent = "Канал оновлень тимчасово недоступний, працює резервне оновлення.";
    startLiveFallback();
  });
  state.socket.on("connect_error", () => {
    document.getElementById("dashboard-status").textContent = "Помилка каналу оновлень, увімкнено резервне оновлення.";
    startLiveFallback();
  });
}

async function refreshDashboard() {
  let overview;
  let vehicles;
  let routes;
  let alerts;
  let maintenance;
  let telemetryRecords;
  let chargingStations;
  let roadAlerts;
  let incidents;
  const softFailures = [];

  const optionalApi = async (url, fallbackValue, label) => {
    try {
      return await api(url);
    } catch (error) {
      softFailures.push(label);
      console.warn(`Optional dashboard request failed for ${url}:`, error);
      return fallbackValue;
    }
  };

  try {
    [overview, vehicles, routes, alerts, maintenance, telemetryRecords, chargingStations, roadAlerts, incidents] = await Promise.all([
      optionalApi("/api/reports/overview", null, "overview"),
      api("/api/telemetry/live"),
      api("/api/routes"),
      optionalApi("/api/reports/driver-alerts", [], "driver alerts"),
      optionalApi("/api/reports/maintenance", [], "maintenance"),
      optionalApi("/api/telemetry", [], "telemetry history"),
      optionalApi("/api/charging-stations", [], "charging stations"),
      optionalApi("/api/road-alerts", [], "road alerts"),
      optionalApi("/api/incidents/active", [], "incidents"),    ]);
  } catch (error) {
    const status = document.getElementById("dashboard-status");
    if (status) status.textContent = `Помилка завантаження даних: ${error.message}`;
    throw error;
  }

  if (!overview) {
    overview = {
      vehicle_count: vehicles.length,
      active_vehicle_count: vehicles.filter((vehicle) => vehicle.status === "active").length,
      active_route_count: routes.filter((route) => route.status === "in_progress").length,
      average_speed_kmh: 0,
    };
  }

  state.vehicles = vehicles;
  syncRouteGeometryCache(routes);
  state.routes = routes;
  state.chargingStations = chargingStations;
  state.roadAlerts = roadAlerts;
  state.incidents = incidents;
  state.persistedTelemetryFeed = latestTelemetryItems(
    telemetryRecords.map((item) => normalizeTelemetryEntry(item)).filter(Boolean)
  );
  mergeTelemetryEntries(
    vehicles
      .filter((vehicle) => vehicle.latest_telemetry)
      .map((vehicle) => ({ vehicle, telemetry: vehicle.latest_telemetry }))
  );

  renderOverview(overview);
  renderVehicleCards();
  renderDashboardRoutes();
  renderRoadAlerts();
  renderEmergencyIncidents();

  scheduleTelemetryTableRender();

  if (softFailures.length) {
    const status = document.getElementById("dashboard-status");
    const currentStatus = status?.textContent || "";
    if (status && (!currentStatus || currentStatus.includes("channel"))) {
      status.textContent = `Частина даних тимчасово недоступна: ${softFailures.join(", ")}`;
    }
  }

  renderSimpleList(
    "alerts-list",
    alerts,
    (item) => `
      <div class="list-row">
        <div class="row-head">
          <strong>${item.driver}</strong>
          <span class="status-pill">${item.speed_kmh} км/год</span>
        </div>
        <small>${formatDateTime(item.timestamp)}</small>
      </div>
    `,
    "Порушень швидкості не зафіксовано."
  );

  renderSimpleList(
    "maintenance-list",
    maintenance,
    (item) => {
      const status = maintenanceStatusInfo(item.status, { isOverdue: item.is_overdue });
      return `
      <div class="list-row maintenance-row">
        <div class="row-head">
          <strong>${item.service_type}</strong>
          <span class="status-pill ${status.className}">${status.label}</span>
        </div>
        <small>${item.vehicle_registration || "Невідомий транспорт"}</small>
        <small>До: ${formatDateTime(item.due_date)}</small>
      </div>
    `;
    },
    "Нагадувань поки немає."
  );

  syncDashboardMapState();
}

async function initDashboard() {
  ensureMap();
  syncDashboardFullscreenButton();
  document.addEventListener("fullscreenchange", () => {
    syncDashboardFullscreenButton();
    if (state.map) {
      window.setTimeout(() => state.map.resize(), 120);
    }
  });
  document.getElementById("dashboard-vehicle-search")?.addEventListener("input", () => {
    renderVehicleCards();
  });
  document.getElementById("route-search")?.addEventListener("input", () => {
    renderDashboardRoutes();
  });
  const runRefresh = async () => {
    try {
      await refreshDashboard();
    } catch (_) {
      // Status text is already updated.
    }
  };

  if (state.map.isStyleLoaded()) {
    await runRefresh();
  } else {
    state.map.on("load", runRefresh);
  }
  document.getElementById("telemetry-search")?.addEventListener("input", () => {
    scheduleTelemetryTableRender(true);
  });
  document.getElementById("refresh-btn")?.addEventListener("click", async () => {
    await runRefresh();
  });
  document.getElementById("map-fullscreen-btn")?.addEventListener("click", async () => {
    try {
      await toggleDashboardMapFullscreen();
    } catch (_) {
      // Keep current layout if fullscreen is unavailable.
    }
  });
  setupSocket();
  if (state.dashboardRefreshTimer) window.clearInterval(state.dashboardRefreshTimer);
  state.dashboardRefreshTimer = window.setInterval(runRefresh, 2500);
}

