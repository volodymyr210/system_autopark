const driverState = {
  token: localStorage.getItem("fleet_token") || "",
  user: JSON.parse(localStorage.getItem("fleet_user") || "null"),
  payload: null,
  map: null,
  socket: null,
  navigationMode: true,
  firstPersonMode: false,
  routeVisible: true,
  selectedRouteId: null,
  refreshTimer: null,
  vehicleMarker: null,
  routeEndMarker: null,
  stationMarkers: new Map(),
  roadAlertMarkers: new Map(),
  routeGeometryCache: new Map(),
  rerouteInFlight: false,
  chargingRerouteInFlight: false,
  lastAutoRerouteAt: 0,
  lastChargingRerouteAt: 0,
  mapHudBound: false,
};

const CHARGING_PROPOSAL_STORAGE_KEY = "fleet_driver_muted_charging_proposals";

function driverHeaders() {
  return driverState.token ? { Authorization: `Bearer ${driverState.token}` } : {};
}

async function driverApi(url, options = {}) {
  const response = await fetch(url, {
    headers: {
      "Content-Type": "application/json",
      ...driverHeaders(),
      ...(options.headers || {}),
    },
    ...options,
  });

  if (!response.ok) {
    const payload = await response.json().catch(() => ({ error: "Не вдалося виконати запит" }));
    throw new Error(payload.error || "Не вдалося виконати запит");
  }
  return response.json();
}

function driverAlert(message, isError = false) {
  const target = document.getElementById("driver-page-alert");
  if (!target) return;
  target.textContent = message || "";
  target.classList.toggle("error", Boolean(isError));
}

function driverDateTime(value) {
  if (!value) return "-";
  return new Date(value).toLocaleString("uk-UA");
}

function driverDuration(minutes) {
  if (minutes == null) return "-";
  const total = Math.max(0, Number(minutes));
  const hours = Math.floor(total / 60);
  const mins = Math.round(total % 60);
  return `${hours} год ${mins.toString().padStart(2, "0")} хв`;
}

function driverCoords(latitude, longitude) {
  if (latitude == null || longitude == null) return "-";
  return `${Number(latitude).toFixed(5)}, ${Number(longitude).toFixed(5)}`;
}

function driverEnergy(source, fuelType = null) {
  if (!source) return "-";
  const resolvedFuelType = fuelType || source.fuel_type || null;
  if (resolvedFuelType !== "electric" && source.fuel_level_liters != null) {
    return `${Number(source.fuel_level_liters).toFixed(2)} L`;
  }
  if (source.battery_level_percent != null) {
    return `${Number(source.battery_level_percent).toFixed(1)}%`;
  }
  if (source.fuel_level_percent != null) {
    return `${Number(source.fuel_level_percent).toFixed(1)}%`;
  }
  return "-";
}

function coordinateQuery(latitude, longitude) {
  if (latitude == null || longitude == null) return "";
  return `${Number(latitude)},${Number(longitude)}`;
}

function routePointQuery(point) {
  if (!Array.isArray(point) || point.length < 2) return "";
  return coordinateQuery(point[1], point[0]);
}

function buildGoogleMapsRouteUrl(route) {
  if (!route) return "";

  const vehicle = driverState.payload?.vehicle || null;
  const geometry = Array.isArray(route.geometry) ? route.geometry : [];
  const firstGeometryPoint = geometry.length ? geometry[0] : null;
  const lastGeometryPoint = geometry.length ? geometry[geometry.length - 1] : null;
  const useVehicleOrigin = route.status === "in_progress" && vehicle?.current_latitude != null && vehicle?.current_longitude != null;

  const origin = useVehicleOrigin
    ? coordinateQuery(vehicle.current_latitude, vehicle.current_longitude)
    : (routePointQuery(firstGeometryPoint) || route.origin_name || "");
  const destination = route.end_latitude != null && route.end_longitude != null
    ? coordinateQuery(route.end_latitude, route.end_longitude)
    : (routePointQuery(lastGeometryPoint) || route.destination_name || "");

  if (!destination) return "";

  const params = new URLSearchParams({
    api: "1",
    destination,
    travelmode: "driving",
  });
  if (origin) {
    params.set("origin", origin);
  }

  return `https://www.google.com/maps/dir/?${params.toString()}`;
}

function hasDetailedDriverRouteGeometry(coordinates) {
  return Array.isArray(coordinates) && coordinates.length >= 3;
}

async function fetchDriverRoadRouteGeometry(route) {
  if (!route) return [];

  if (hasDetailedDriverRouteGeometry(route.geometry)) {
    driverState.routeGeometryCache.set(route.id, route.geometry);
    return route.geometry;
  }

  const cachedGeometry = driverState.routeGeometryCache.get(route.id);
  if (hasDetailedDriverRouteGeometry(cachedGeometry)) {
    return cachedGeometry;
  }

  if (
    route.start_longitude == null
    || route.start_latitude == null
    || route.end_longitude == null
    || route.end_latitude == null
  ) {
    return Array.isArray(route.geometry) ? route.geometry : [];
  }

  const coordinates = `${route.start_longitude},${route.start_latitude};${route.end_longitude},${route.end_latitude}`;
  const url = `https://router.project-osrm.org/route/v1/driving/${coordinates}?overview=full&geometries=geojson`;

  try {
    const response = await fetch(url);
    if (!response.ok) throw new Error("route-fetch-failed");
    const payload = await response.json();
    const geometry = payload.routes?.[0]?.geometry?.coordinates;
    if (!hasDetailedDriverRouteGeometry(geometry)) throw new Error("route-geometry-missing");
    driverState.routeGeometryCache.set(route.id, geometry);
    route.geometry = geometry;
    return geometry;
  } catch (_) {
    const fallback = Array.isArray(route.geometry) ? route.geometry : [];
    driverState.routeGeometryCache.set(route.id, fallback);
    return fallback;
  }
}

function mutedChargingProposalKeys() {
  try {
    return JSON.parse(localStorage.getItem(CHARGING_PROPOSAL_STORAGE_KEY) || "[]");
  } catch (_) {
    return [];
  }
}

function rememberChargingProposalKey(key) {
  if (!key) return;
  const keys = new Set(mutedChargingProposalKeys());
  keys.add(key);
  localStorage.setItem(CHARGING_PROPOSAL_STORAGE_KEY, JSON.stringify([...keys].slice(-40)));
}

function chargingProposalKey(route) {
  const proposal = route?.ev_charging_reroute_proposal;
  if (!route?.id || !proposal) return "";
  const stationId = proposal.station?.id || proposal.reason || "station";
  return `${route.id}:${stationId}`;
}

function isChargingProposalMuted(route) {
  const key = chargingProposalKey(route);
  return !key || mutedChargingProposalKeys().includes(key);
}

function activeChargingProposal(route) {
  const proposal = route?.ev_charging_reroute_proposal;
  if (!proposal || isChargingProposalMuted(route)) return null;
  return proposal;
}

function routeById(routeId) {
  const resolvedId = Number(routeId);
  if (driverState.payload?.current_route?.id === resolvedId) {
    return driverState.payload.current_route;
  }
  return (driverState.payload?.routes || []).find((route) => route.id === resolvedId) || null;
}

function vehicleHasActiveTrip(vehicleId, routes = driverState.payload?.routes || []) {
  return routes.some(
    (route) => Number(route.vehicle_id) === Number(vehicleId) && route.status === "in_progress",
  );
}

function driverVehicleStatusInfo(vehicle, routes = driverState.payload?.routes || []) {
  if (!vehicle) return { label: "-", className: "" };
  if (vehicle.status === "maintenance") {
    return { label: "На сервісі", className: "warning" };
  }
  if (vehicle.status === "offline") {
    return { label: "Поза мережею", className: "inactive" };
  }
  if (vehicleHasActiveTrip(vehicle.id, routes)) {
    return { label: "Активний", className: "live" };
  }
  return { label: "Не активний", className: "inactive" };
}

function preferredDriverRoute(payload = driverState.payload) {
  const currentRoute = payload?.current_route || null;
  const routes = payload?.routes || [];

  if (driverState.selectedRouteId != null) {
    if (currentRoute?.id === driverState.selectedRouteId) {
      return currentRoute;
    }
    const selectedRoute = routes.find((route) => route.id === driverState.selectedRouteId);
    if (selectedRoute) {
      return selectedRoute;
    }
  }

  return currentRoute
    || routes.find((route) => route.status === "in_progress")
    || routes.find((route) => route.status === "planned")
    || routes[0]
    || null;
}

function replaceDriverRoute(route) {
  if (!route) return;
  driverState.selectedRouteId = route.id;
  driverState.routeVisible = true;

  if (driverState.payload) {
    driverState.payload.current_route = route;
    const routes = driverState.payload.routes || [];
    const existingIndex = routes.findIndex((item) => item.id === route.id);
    if (existingIndex >= 0) {
      routes.splice(existingIndex, 1, route);
    } else {
      routes.unshift(route);
    }
    driverState.payload.routes = routes;
  }

  renderCurrentRoute(route);
  renderDriverRoutes(driverState.payload?.routes || [route]);
  showDriverRoute(route);
  updateMapModeButtons();
}

function createDriverMapMarkerElement(kind, options = {}) {
  const element = document.createElement("div");
  element.className = `map-marker map-marker--${kind}${options.className ? ` ${options.className}` : ""}`;
  element.innerHTML = `<span class="map-marker__glyph">${options.glyph || ""}</span>`;
  if (options.title) element.title = options.title;
  return element;
}

function roadAlertStatusLabel(status) {
  const labels = {
    closed: "Перекрито",
    restricted: "Обмежено",
    warning: "Увага",
  };
  return labels[status] || "Увага";
}

function incidentTypeLabel(type) {
  const labels = {
    sos: "Терміновий виклик",
    accident: "ДТП",
    breakdown: "Поломка",
    medical: "Медична допомога",
    security: "Небезпека",
  };
  return labels[type] || "Інцидент";
}

function incidentStatusLabel(status) {
  const labels = {
    new: "Новий",
    acknowledged: "Підтверджено",
    resolved: "Закрито",
  };
  return labels[status] || status || "-";
}

function incidentSeverityClass(severity) {
  const classes = {
    critical: "error",
    high: "warning",
    medium: "live",
  };
  return classes[severity] || "warning";
}

function vehicleHeading(vehicle) {
  const heading = vehicle?.latest_telemetry?.heading_degrees;
  return Number.isFinite(Number(heading)) ? Number(heading) : 0;
}

function destinationPoint(longitude, latitude, bearingDegrees, distanceMeters) {
  const earthRadius = 6371000;
  const angularDistance = distanceMeters / earthRadius;
  const bearing = bearingDegrees * Math.PI / 180;
  const lat1 = latitude * Math.PI / 180;
  const lon1 = longitude * Math.PI / 180;

  const lat2 = Math.asin(
    Math.sin(lat1) * Math.cos(angularDistance)
    + Math.cos(lat1) * Math.sin(angularDistance) * Math.cos(bearing)
  );
  const lon2 = lon1 + Math.atan2(
    Math.sin(bearing) * Math.sin(angularDistance) * Math.cos(lat1),
    Math.cos(angularDistance) - Math.sin(lat1) * Math.sin(lat2)
  );

  return [
    lon2 * 180 / Math.PI,
    lat2 * 180 / Math.PI,
  ];
}

function routeStatusLabel(status) {
  const labels = {
    planned: "Заплановано",
    in_progress: "У дорозі",
    completed: "Завершено",
  };
  return labels[status] || status || "-";
}

function statusLabel(status) {
  const labels = {
    available: "Доступний",
    on_trip: "У рейсі",
    on_break: "Перерва",
    delay: "Затримка",
    offline: "Поза мережею",
    active: "Активний",
    idle: "Очікує",
    maintenance: "На сервісі",
  };
  return labels[status] || status || "-";
}

function driverRiskBadgeClass(level) {
  const classes = {
    critical: "error",
    high: "warning",
    medium: "live",
    low: "",
  };
  return classes[level] || "";
}

function driverRiskLabel(score) {
  const resolvedScore = Math.max(0, Number(score ?? 0));
  if (resolvedScore <= 0) return "немає";
  if (resolvedScore < 20) return "малий";
  if (resolvedScore < 45) return "середній";
  if (resolvedScore < 70) return "високий";
  return "критичний";
}

function renderRouteAssessment(assessment) {
  if (!assessment) return "";

  const factorMarkup = (assessment.factors || []).length
    ? assessment.factors.map((factor) => `<span class="mini-chip">${factor}</span>`).join("")
    : "<span class='mini-chip'>критичних факторів не виявлено</span>";

  const weatherWarningMarkup = assessment.weather_warning
    ? `
      <div class="route-warning-box route-warning-soft">
        <strong>Попередження про погоду</strong>
        <small>${assessment.weather_warning_text || "На маршруті зараз погіршені погодні умови."}</small>
      </div>
    `
    : "";
  const autoRerouteMarkup = assessment.auto_reroute_recommended
    ? `
      <div class="route-warning-box">
        <strong>Автоматична перебудова маршруту</strong>
        <small>${assessment.auto_reroute_message || "Система готує альтернативний маршрут."}</small>
      </div>
    `
    : "";
  const energyPlan = assessment.energy_analysis;
  const energyMarkup = energyPlan
    ? `
      <div class="route-warning-box route-warning-soft">
        <strong>Енергоспоживання</strong>
        <small>${energyPlan.summary || "Енергоаналіз готовий."}</small>
        <small>Поточний заряд: ${Number(energyPlan.current_charge_percent || 0).toFixed(1)}% · Запас ходу: ${Number(energyPlan.safe_range_km || 0).toFixed(1)} км</small>
        ${energyPlan.charging_stop_station ? `<small>Рекомендована зарядка: ${energyPlan.charging_stop_station.name}</small>` : ""}
      </div>
    `
    : "";

  return `
    <div class="route-assessment-card">
      <div class="driver-info-item">
        <strong>Погодні умови та стан дороги</strong>
        <span class="status-pill ${driverRiskBadgeClass(assessment.level)}">Ризик: ${driverRiskLabel(assessment.score)}</span>
      </div>
      <small>Погода зараз: ${assessment.current_weather_summary || "Погодні дані тимчасово недоступні"}</small>
      <div class="route-insight-meta">
        <span class="muted">Стан дороги: ${assessment.road_status_label || "невідомий"}</span>
        <span class="muted">Час у дорозі: ${driverDuration(assessment.estimated_duration_minutes)}</span>
        <span class="muted">Оновлено: ${driverDateTime(assessment.weather_updated_at)}</span>
      </div>
      ${energyMarkup}
      ${weatherWarningMarkup}
      ${autoRerouteMarkup}
      <div class="route-factor-list">${factorMarkup}</div>
    </div>
  `;
}

function renderChargingRerouteProposal(route) {
  const proposal = activeChargingProposal(route);
  if (!proposal) return "";

  const proposalKey = chargingProposalKey(route);
  if (!proposal.available) {
    return `
      <div class="route-warning-box route-warning-charging">
        <strong>Критично низький заряд</strong>
        <small>Система не змогла підібрати доступну зарядну станцію. Поточний маршрут залишено без змін.</small>
        <div class="driver-route-actions">
          <button class="mini-btn ghost" type="button" data-dismiss-charging-reroute="${proposalKey}">
            Продовжити без зміни
          </button>
        </div>
      </div>
    `;
  }

  const station = proposal.station || {};
  const stationName = station.name || "найближча зарядна станція";
  const stationDistance = Number(proposal.distance_to_station_km || 0).toFixed(1);
  const arrivalCharge = Number(proposal.station_arrival_battery_percent || 0).toFixed(1);
  const finishCharge = Number(proposal.predicted_arrival_after_charge_percent || 0).toFixed(1);

  return `
    <div class="route-warning-box route-warning-charging">
      <strong>Низький заряд: запропоновано зміну маршруту</strong>
      <small>Заряд зараз: ${Number(proposal.current_charge_percent || 0).toFixed(1)}%. Критичний поріг: ${Number(proposal.critical_threshold_percent || 0).toFixed(1)}%.</small>
      <small>Пропозиція: заїхати на ${stationName} приблизно через ${stationDistance} км.</small>
      <small>Очікуваний заряд біля станції: ${arrivalCharge}%. Після зарядки до фінішу: близько ${finishCharge}%.</small>
      <div class="driver-route-actions">
        <button class="mini-btn confirm" type="button" data-confirm-charging-reroute="${route.id}">
          Підтвердити зміну
        </button>
        <button class="mini-btn ghost" type="button" data-dismiss-charging-reroute="${proposalKey}">
          Їхати без зміни
        </button>
      </div>
    </div>
  `;
}

function renderDriverSummary(summary = {}) {
  const target = document.getElementById("driver-summary");
  if (!target) return;

  const cards = [
    ["Маршрутів", summary.route_count ?? 0],
    ["Активних", summary.active_route_count ?? 0],
    ["Завершено", summary.completed_route_count ?? 0],
    ["Планова дистанція", `${Number(summary.planned_distance_km ?? 0).toFixed(1)} км`],
    ["Сер. швидкість", `${Number(summary.average_speed_kmh ?? 0).toFixed(1)} км/год`],
  ];

  target.innerHTML = cards.map(([label, value]) => `
    <article class="metric-card">
      <span>${label}</span>
      <strong>${value}</strong>
    </article>
  `).join("");
}

function renderDriverStatusActions(options = [], currentStatus = "") {
  const target = document.getElementById("driver-status-actions");
  if (!target) return;

  const filteredOptions = options.filter((option) => option !== "offline");

  target.innerHTML = filteredOptions.map((option) => `
    <button
      class="button ghost driver-status-btn ${currentStatus === option ? "is-active" : ""}"
      type="button"
      data-driver-status="${option}"
    >
      ${statusLabel(option)}
    </button>
  `).join("");

  target.querySelectorAll("[data-driver-status]").forEach((button) => {
    button.addEventListener("click", async () => {
      try {
        const payload = await driverApi("/api/driver/status", {
          method: "POST",
          body: JSON.stringify({ status: button.dataset.driverStatus }),
        });
        if (driverState.payload) driverState.payload.driver = payload.driver;
        renderDriverStatusActions(filteredOptions, payload.driver?.status);
        renderDriverProfile(payload.driver);
        driverAlert(payload.message || "Статус оновлено.");
      } catch (error) {
        driverAlert(error.message, true);
      }
    });
  });
}

function renderDriverProfile(driver) {
  const target = document.getElementById("driver-profile-card");
  if (!target) return;
  if (!driver) {
    target.innerHTML = "<p class='muted'>Профіль водія не знайдено.</p>";
    return;
  }

  target.innerHTML = `
    <div class="driver-info-item">
      <strong>${driver.full_name}</strong>
      <span class="status-pill">${statusLabel(driver.status)}</span>
    </div>
  `;
}

function renderDriverVehicle(vehicle) {
  const target = document.getElementById("driver-vehicle-card");
  if (!target) return;
  if (!vehicle) {
    target.innerHTML = "<p class='muted'>Транспорт ще не призначено.</p>";
    return;
  }

  const telemetry = vehicle.latest_telemetry || {};
  const status = driverVehicleStatusInfo(vehicle);
  target.innerHTML = `
    <div class="driver-info-item">
      <strong>${vehicle.registration_number}</strong>
      <span class="status-pill ${status.className}">${status.label}</span>
    </div>
    <small>${vehicle.model} / ${vehicle.category}</small>
    <small>Пробіг: ${Number(vehicle.odometer_km || 0).toFixed(1)} км</small>
    <small>Швидкість: ${Number(telemetry.speed_kmh || 0).toFixed(1)} км/год</small>
    <small>Паливо / заряд: ${driverEnergy(telemetry, vehicle.fuel_type)}</small>
  `;
}

function renderDriverIncidents(incidents = []) {
  const target = document.getElementById("driver-incidents-list");
  if (!target) return;

  target.innerHTML = incidents.length
    ? incidents.map((incident) => `
      <div class="list-row incident-card">
        <div class="row-head">
          <strong>${incidentTypeLabel(incident.incident_type)}</strong>
          <span class="status-pill ${incidentSeverityClass(incident.severity)}">${incidentStatusLabel(incident.status)}</span>
        </div>
        <small>${driverDateTime(incident.created_at)}</small>
        ${incident.message ? `<small>${incident.message}</small>` : ""}
        ${incident.vehicle_registration ? `<small>Транспорт: ${incident.vehicle_registration}</small>` : ""}
        ${incident.acknowledged_at ? `<small>Підтверджено: ${driverDateTime(incident.acknowledged_at)}</small>` : ""}
        ${incident.resolved_at ? `<small>Закрито: ${driverDateTime(incident.resolved_at)}</small>` : ""}
      </div>
    `).join("")
    : "";
}

function renderDriverRoadAlerts(alerts = []) {
  const target = document.getElementById("driver-road-alerts");
  if (!target) return;

  target.innerHTML = alerts.length
    ? alerts.map((item) => `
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
    `).join("")
    : "<div class='list-row'><small>Поруч із маршрутом немає актуальних офіційних перекриттів.</small></div>";
}

async function rerouteDriverRoute(routeId, automatic = false, options = {}) {
  if (!routeId || driverState.rerouteInFlight) return;
  driverState.rerouteInFlight = true;
  try {
    const payload = await driverApi(`/api/driver/routes/${routeId}/reroute`, {
      method: "POST",
      body: JSON.stringify({
        reason: options.reason || null,
        prefer_alternative: options.preferAlternative !== false,
      }),
    });
    driverState.lastAutoRerouteAt = Date.now();
    driverAlert(
      automatic
        ? (payload.message || "Маршрут автоматично адаптовано.")
        : (payload.message || "Маршрут адаптовано."),
    );
    await loadDriverDashboard();
  } catch (error) {
    driverAlert(error.message, true);
  } finally {
    driverState.rerouteInFlight = false;
  }
}

function bindDriverRouteButtons(scope) {
  scope.querySelectorAll("[data-show-route]").forEach((button) => {
    button.addEventListener("click", () => {
      const routeId = Number(button.dataset.showRoute);
      driverState.selectedRouteId = routeId;
      driverState.routeVisible = true;
      const route = selectedDriverRoute();
      showDriverRoute(route);
      renderDriverRoutes(driverState.payload?.routes || []);
      renderCurrentRoute(driverState.payload?.current_route && driverState.payload.current_route.id === routeId
        ? driverState.payload.current_route
        : route);
    });
  });

  scope.querySelectorAll("[data-open-google-route]").forEach((button) => {
    button.addEventListener("click", () => {
      const routeId = Number(button.dataset.openGoogleRoute);
      const routes = driverState.payload?.routes || [];
      const route = driverState.payload?.current_route?.id === routeId
        ? driverState.payload.current_route
        : routes.find((item) => item.id === routeId);
      const url = buildGoogleMapsRouteUrl(route);
      if (!url) {
        driverAlert("Не вдалося сформувати маршрут для Google Maps.", true);
        return;
      }
      window.open(url, "_blank", "noopener,noreferrer");
    });
  });

  scope.querySelectorAll("[data-toggle-navigation]").forEach((button) => {
    button.addEventListener("click", () => {
      if (driverState.firstPersonMode) {
        driverState.firstPersonMode = false;
        driverState.navigationMode = true;
      } else {
        driverState.navigationMode = !driverState.navigationMode;
      }
      const route = selectedDriverRoute();
      updateMapModeButtons();
      renderCurrentRoute(driverState.payload?.current_route || route);
      showDriverRoute(route);
      if (driverState.navigationMode) {
        followVehicleCamera(driverState.payload?.vehicle, true);
      }
    });
  });

  scope.querySelectorAll("[data-toggle-first-person]").forEach((button) => {
    button.addEventListener("click", () => {
      driverState.firstPersonMode = !driverState.firstPersonMode;
      driverState.navigationMode = driverState.firstPersonMode || driverState.navigationMode;
      const route = selectedDriverRoute();
      updateMapModeButtons();
      renderCurrentRoute(driverState.payload?.current_route || route);
      showDriverRoute(route);
      if (driverState.navigationMode) {
        followVehicleCamera(driverState.payload?.vehicle, true);
      }
    });
  });

  scope.querySelectorAll("[data-start-route]").forEach((button) => {
    button.addEventListener("click", async () => {
      try {
        const payload = await driverApi(`/api/driver/routes/${button.dataset.startRoute}/start`, { method: "POST" });
        driverAlert(payload.message || "Рейс розпочато.");
        await loadDriverDashboard();
      } catch (error) {
        driverAlert(error.message, true);
      }
    });
  });

  scope.querySelectorAll("[data-complete-route]").forEach((button) => {
    button.addEventListener("click", async () => {
      try {
        const payload = await driverApi(`/api/driver/routes/${button.dataset.completeRoute}/complete`, { method: "POST" });
        driverAlert(payload.message || "Рейс завершено.");
        await loadDriverDashboard();
      } catch (error) {
        driverAlert(error.message, true);
      }
    });
  });

  scope.querySelectorAll("[data-confirm-charging-reroute]").forEach((button) => {
    button.addEventListener("click", async () => {
      if (driverState.chargingRerouteInFlight) return;
      driverState.chargingRerouteInFlight = true;
      button.disabled = true;
      try {
        const routeId = button.dataset.confirmChargingReroute;
        const route = routeById(routeId);
        rememberChargingProposalKey(chargingProposalKey(route));
        const payload = await driverApi(`/api/driver/routes/${routeId}/charging-reroute`, { method: "POST" });
        driverState.lastChargingRerouteAt = Date.now();
        driverState.lastAutoRerouteAt = Date.now();
        replaceDriverRoute(payload.route);
        driverAlert(payload.message || "Маршрут оновлено через зарядну станцію.");
        window.setTimeout(() => {
          loadDriverDashboard().catch(() => {
            // The confirmed route is already visible; keep it if a background refresh fails.
          });
        }, 300);
      } catch (error) {
        driverAlert(error.message, true);
      } finally {
        driverState.chargingRerouteInFlight = false;
        button.disabled = false;
      }
    });
  });

  scope.querySelectorAll("[data-dismiss-charging-reroute]").forEach((button) => {
    button.addEventListener("click", () => {
      rememberChargingProposalKey(button.dataset.dismissChargingReroute);
      const route = selectedDriverRoute();
      renderCurrentRoute(driverState.payload?.current_route || route);
      driverAlert("Пропозицію зарядки відхилено. Поточний маршрут залишено без змін.");
    });
  });

}

function renderCurrentRoute(route) {
  const target = document.getElementById("driver-current-route");
  const caption = document.getElementById("driver-map-caption");
  if (!target || !caption) return;

  if (!route) {
    target.innerHTML = "<p class='muted'>Немає активного або запланованого рейсу.</p>";
    caption.textContent = "Маршрут ще не вибрано";
    return;
  }

  caption.textContent = `${route.origin_name} -> ${route.destination_name}`;
  const warningMarkup = route.is_off_route
    ? `<div class="route-warning-box">
         <strong>Виявлено відхилення від маршруту</strong>
         <small>Система перебудує шлях автоматично. Поточне відхилення: ${Number(route.deviation_meters || 0).toFixed(0)} м</small>
       </div>`
    : (route.road_alerts?.length
        ? `<div class="route-warning-box route-warning-soft">
             <strong>На маршруті є офіційні дорожні обмеження</strong>
             <small>${route.road_alerts[0].title}</small>
           </div>`
        : "");
  const assessmentMarkup = renderRouteAssessment(route.route_assessment);
  const chargingProposalMarkup = renderChargingRerouteProposal(route);
  target.innerHTML = `
    <div class="driver-info-item">
      <strong>${route.name}</strong>
      <span class="status-pill">${routeStatusLabel(route.status)}</span>
    </div>
    <small>Напрямок: ${route.origin_name} -> ${route.destination_name}</small>
    <small>Дистанція: ${Number(route.planned_distance_km || 0).toFixed(1)} км</small>
    <small>Початок: ${driverDateTime(route.planned_start_at)}</small>
    <small>Завершення: ${driverDateTime(route.planned_end_at)}</small>
    <small>Тривалість: ${driverDuration(route.duration_minutes)}</small>
    ${warningMarkup}
    ${chargingProposalMarkup}
    ${assessmentMarkup}
    <div class="driver-route-actions">
      ${route.can_start ? `<button class="mini-btn ghost" type="button" data-start-route="${route.id}">Почати рейс</button>` : ""}
      ${route.can_complete ? `<button class="mini-btn ghost" type="button" data-complete-route="${route.id}">Завершити рейс</button>` : ""}
      <button class="mini-btn ghost" type="button" data-open-google-route="${route.id}">Google Maps</button>
    </div>
  `;

  bindDriverRouteButtons(target);
}

function renderDriverRoutes(routes = []) {
  const body = document.getElementById("driver-routes-body");
  if (!body) return;

  body.innerHTML = routes.length
    ? routes.map((route) => `
      <tr>
        <td>${route.name}</td>
        <td>${route.origin_name} -> ${route.destination_name}</td>
        <td>${routeStatusLabel(route.status)}</td>
        <td>
          <div class="table-actions">
            <button class="mini-btn ghost" type="button" data-show-route="${route.id}">
              На карті
            </button>
            ${route.can_start ? `<button class="mini-btn ghost" type="button" data-start-route="${route.id}">Почати</button>` : ""}
            ${route.can_complete ? `<button class="mini-btn ghost" type="button" data-complete-route="${route.id}">Завершити</button>` : ""}
            <button class="mini-btn ghost" type="button" data-open-google-route="${route.id}">Google Maps</button>
          </div>
        </td>
      </tr>
    `).join("")
    : `<tr><td colspan="4">Для цього водія ще немає маршрутів.</td></tr>`;

  bindDriverRouteButtons(body);
}

function updateMapModeButtons() {
  const overviewButton = document.getElementById("driver-overview-btn");
  const followButton = document.getElementById("driver-follow-btn");
  const routeVisibilityButton = document.getElementById("driver-route-visibility-btn");
  const fullscreenButton = document.getElementById("driver-fullscreen-btn");
  const panel = document.getElementById("driver-map-panel");
  if (overviewButton) {
    overviewButton.classList.toggle("is-active", !driverState.navigationMode);
  }
  if (followButton) {
    followButton.classList.toggle("is-active", driverState.navigationMode);
  }
  if (routeVisibilityButton) {
    routeVisibilityButton.textContent = driverState.routeVisible ? "Сховати" : "Показати";
    routeVisibilityButton.classList.toggle("is-active", driverState.routeVisible);
  }
  if (fullscreenButton && panel) {
    const isFullscreen = document.fullscreenElement === panel;
    fullscreenButton.textContent = isFullscreen ? "Згорнути" : "На весь екран";
    fullscreenButton.classList.toggle("is-active", isFullscreen);
  }
}

async function toggleDriverMapFullscreen() {
  const panel = document.getElementById("driver-map-panel");
  if (!panel) return;

  if (document.fullscreenElement === panel) {
    await document.exitFullscreen();
  } else {
    await panel.requestFullscreen();
  }
}

function ensureDriverMap() {
  if (driverState.map || !document.getElementById("driver-map")) return;
  driverState.map = new maplibregl.Map({
    container: "driver-map",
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
    zoom: 13.4,
  });
  driverState.map.addControl(new maplibregl.NavigationControl(), "top-right");

  driverState.map.on("load", () => {
    if (!driverState.map.getSource("driver-route")) {
      driverState.map.addSource("driver-route", {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
      });
      driverState.map.addLayer({
        id: "driver-route-line",
        type: "line",
        source: "driver-route",
        paint: {
          "line-color": "#c28a1f",
          "line-width": 5,
        },
      });
    }
  });
}

function updateDriverVehicleMarker(vehicle) {
  if (!driverState.map || !vehicle || vehicle.current_longitude == null || vehicle.current_latitude == null) return;

  if (!driverState.vehicleMarker) {
    const el = document.createElement("div");
    el.className = "driver-nav-marker";
    el.innerHTML = "<span></span>";
    driverState.vehicleMarker = new maplibregl.Marker({ element: el, rotationAlignment: "map" })
      .setLngLat([vehicle.current_longitude, vehicle.current_latitude])
      .addTo(driverState.map);
  } else {
    driverState.vehicleMarker.setLngLat([vehicle.current_longitude, vehicle.current_latitude]);
  }

  driverState.vehicleMarker.setRotation(vehicleHeading(vehicle));
}

function removeDriverRouteEndMarker() {
  if (!driverState.routeEndMarker) return;
  driverState.routeEndMarker.remove();
  driverState.routeEndMarker = null;
}

function updateDriverRouteEndMarker(route) {
  if (!driverState.map || !route || !driverState.routeVisible) {
    removeDriverRouteEndMarker();
    return;
  }

  const geometry = route.geometry || [];
  const lastGeometryPoint = geometry.length ? geometry[geometry.length - 1] : null;
  const endPoint = lastGeometryPoint || (
    route.end_longitude != null && route.end_latitude != null
      ? [route.end_longitude, route.end_latitude]
      : null
  );
  if (!endPoint) {
    removeDriverRouteEndMarker();
    return;
  }

  if (!driverState.routeEndMarker) {
    const element = createDriverMapMarkerElement("route-end", {
      glyph: "F",
      title: "Кінцева точка маршруту",
    });
    driverState.routeEndMarker = new maplibregl.Marker({ element, anchor: "center" })
      .setLngLat(endPoint)
      .setPopup(new maplibregl.Popup({ offset: 20, closeButton: false }).setHTML(`
        <strong>Фініш маршруту</strong><br>
        ${route.destination_name || "Кінцева точка"}
      `))
      .addTo(driverState.map);
  } else {
    driverState.routeEndMarker.setLngLat(endPoint);
    driverState.routeEndMarker.getPopup().setHTML(`
      <strong>Фініш маршруту</strong><br>
      ${route.destination_name || "Кінцева точка"}
    `);
  }
}

function focusDriverVehicle(vehicle, immediate = false) {
  if (!driverState.map || !vehicle || vehicle.current_longitude == null || vehicle.current_latitude == null) return;

  const camera = {
    center: [vehicle.current_longitude, vehicle.current_latitude],
    zoom: Math.max(driverState.map.getZoom(), 17.1),
    pitch: driverState.map.getPitch(),
    bearing: driverState.map.getBearing(),
    essential: true,
  };

  if (immediate) {
    driverState.map.jumpTo(camera);
    return;
  }

  driverState.map.easeTo({
    ...camera,
    duration: 700,
  });
}

function showDriverOverview(vehicle, immediate = false) {
  if (!driverState.map || !vehicle || vehicle.current_longitude == null || vehicle.current_latitude == null) return;

  const camera = {
    center: [vehicle.current_longitude, vehicle.current_latitude],
    zoom: Math.max(driverState.map.getZoom(), 17.1),
    pitch: 0,
    bearing: 0,
    essential: true,
  };

  if (immediate) {
    driverState.map.jumpTo(camera);
    return;
  }

  driverState.map.easeTo({
    ...camera,
    duration: 700,
  });
}

function followVehicleCamera(vehicle, immediate = false) {
  if (
    !driverState.map ||
    !driverState.navigationMode ||
    !vehicle ||
    vehicle.current_longitude == null ||
    vehicle.current_latitude == null
  ) {
    return;
  }

  const isMobileViewport = window.innerWidth < 720;
  const currentBearing = driverState.map.getBearing();
  const targetBearing = vehicleHeading(vehicle);
  const bearingDelta = Math.abs((((targetBearing - currentBearing) % 360) + 540) % 360 - 180);
  const lookAheadMeters = driverState.firstPersonMode
    ? (isMobileViewport ? 55 : 78)
    : (isMobileViewport ? 20 : 30);
  const centerAhead = destinationPoint(
    vehicle.current_longitude,
    vehicle.current_latitude,
    targetBearing,
    lookAheadMeters,
  );
  const camera = {
    center: centerAhead,
    zoom: Math.max(driverState.map.getZoom(), driverState.firstPersonMode ? 17.9 : 16.8),
    bearing: targetBearing,
    pitch: driverState.firstPersonMode ? 78 : 67,
    padding: isMobileViewport
      ? (driverState.firstPersonMode
          ? { top: 10, right: 16, bottom: 190, left: 16 }
          : { top: 24, right: 20, bottom: 150, left: 20 })
      : (driverState.firstPersonMode
          ? { top: 18, right: 26, bottom: 300, left: 26 }
          : { top: 40, right: 40, bottom: 240, left: 40 }),
    essential: true,
  };

  if (immediate) {
    driverState.map.jumpTo(camera);
    return;
  }

  driverState.map.easeTo({
    ...camera,
    duration: 900,
  });
}

function syncDriverStations(vehicle, stations = []) {
  if (!driverState.map) return;
  const shouldShow = vehicle?.fuel_type === "electric";
  const activeIds = new Set();

  if (shouldShow) {
    stations.forEach((station) => {
      activeIds.add(station.id);
      let marker = driverState.stationMarkers.get(station.id);
      if (!marker) {
        const element = createDriverMapMarkerElement("charging", {
          glyph: "&#9889;",
          title: station.name,
        });
        marker = new maplibregl.Marker({ element, anchor: "center" })
          .setLngLat([station.longitude, station.latitude])
          .setPopup(new maplibregl.Popup({ offset: 20, closeButton: false }).setHTML(`
            <strong>${station.name}</strong><br>
            ${station.power_kw ?? "-"} kW
          `))
          .addTo(driverState.map);
        driverState.stationMarkers.set(station.id, marker);
      }
    });
  }

  driverState.stationMarkers.forEach((marker, stationId) => {
    if (activeIds.has(stationId)) return;
    marker.remove();
    driverState.stationMarkers.delete(stationId);
  });
}

function syncDriverRoadAlertMarkers(alerts = []) {
  if (!driverState.map) return;
  const activeIds = new Set();

  alerts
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

      let marker = driverState.roadAlertMarkers.get(markerId);
      if (!marker) {
        const element = createDriverMapMarkerElement("road-alert", {
          glyph: "!",
          title: alert.title,
        });
        marker = new maplibregl.Marker({ element, anchor: "center" })
          .setLngLat([alert.longitude, alert.latitude])
          .setPopup(new maplibregl.Popup({ offset: 20, closeButton: false }).setHTML(popupHtml))
          .addTo(driverState.map);
        driverState.roadAlertMarkers.set(markerId, marker);
      } else {
        marker.setLngLat([alert.longitude, alert.latitude]);
        marker.getPopup().setHTML(popupHtml);
      }
    });

  driverState.roadAlertMarkers.forEach((marker, markerId) => {
    if (activeIds.has(markerId)) return;
    marker.remove();
    driverState.roadAlertMarkers.delete(markerId);
  });
}

async function showDriverRoute(route) {
  if (!driverState.map || !driverState.map.getSource("driver-route")) return;

  const source = driverState.map.getSource("driver-route");
  if (!route || !driverState.routeVisible) {
    source.setData({ type: "FeatureCollection", features: [] });
    removeDriverRouteEndMarker();
    return;
  }

  const coordinates = await fetchDriverRoadRouteGeometry(route);
  source.setData({
    type: "FeatureCollection",
    features: coordinates.length >= 2
      ? [{
          type: "Feature",
          geometry: {
            type: "LineString",
            coordinates,
          },
          properties: { id: route.id },
        }]
      : [],
  });
  route.geometry = coordinates;
  updateDriverRouteEndMarker(route);

  const vehicle = driverState.payload?.vehicle;
  if (driverState.navigationMode) {
    followVehicleCamera(vehicle, true);
  }
}

function bindDriverMapHud() {
  if (driverState.mapHudBound) return;

  document.getElementById("driver-overview-btn")?.addEventListener("click", () => {
    driverState.navigationMode = false;
    driverState.firstPersonMode = false;
    updateMapModeButtons();
    renderCurrentRoute(driverState.payload?.current_route || selectedDriverRoute());
    showDriverRoute(selectedDriverRoute());
    showDriverOverview(driverState.payload?.vehicle);
  });

  document.getElementById("driver-follow-btn")?.addEventListener("click", () => {
    driverState.navigationMode = true;
    driverState.firstPersonMode = true;
    updateMapModeButtons();
    renderCurrentRoute(driverState.payload?.current_route || selectedDriverRoute());
    showDriverRoute(selectedDriverRoute());
    followVehicleCamera(driverState.payload?.vehicle, true);
  });

  document.getElementById("driver-focus-btn")?.addEventListener("click", () => {
    const vehicle = driverState.payload?.vehicle;
    if (driverState.navigationMode) {
      followVehicleCamera(vehicle, true);
      return;
    }
    focusDriverVehicle(vehicle);
  });

  document.getElementById("driver-route-visibility-btn")?.addEventListener("click", () => {
    driverState.routeVisible = !driverState.routeVisible;
    showDriverRoute(selectedDriverRoute());
    renderCurrentRoute(driverState.payload?.current_route || selectedDriverRoute());
    renderDriverRoutes(driverState.payload?.routes || []);
    updateMapModeButtons();
  });

  document.getElementById("driver-fullscreen-btn")?.addEventListener("click", async () => {
    try {
      await toggleDriverMapFullscreen();
    } catch (_) {
      // Keep current layout if fullscreen is unavailable.
    }
  });

  document.addEventListener("fullscreenchange", () => {
    if (driverState.map) {
      window.setTimeout(() => driverState.map.resize(), 120);
    }
    updateMapModeButtons();
  });

  driverState.mapHudBound = true;
  updateMapModeButtons();
}

function selectedDriverRoute() {
  const route = preferredDriverRoute(driverState.payload);
  if (route && driverState.selectedRouteId == null) {
    driverState.selectedRouteId = route.id;
  }
  return route;
}

async function maybeAutoReroute(route) {
  if (!route?.id || !route.reroute_available) return;
  const now = Date.now();
  if (now - driverState.lastChargingRerouteAt < 60000) return;
  if (driverState.rerouteInFlight || now - driverState.lastAutoRerouteAt < 45000) return;
  if (route.is_off_route) {
    await rerouteDriverRoute(route.id, true, { reason: "off_route", preferAlternative: true });
    return;
  }
  if (route.auto_reroute_recommended) {
    driverAlert(route.auto_reroute_message || "Виявлено умови для автоматичної перебудови маршруту.", true);
    await rerouteDriverRoute(route.id, true, {
      reason: route.auto_reroute_reason || "route_conditions",
      preferAlternative: true,
    });
  }
}

function applyDriverPayload(payload) {
  driverState.payload = payload;
  if (driverState.selectedRouteId == null && payload.current_route) {
    driverState.selectedRouteId = payload.current_route.id;
  }
  const preferredRoute = preferredDriverRoute(payload);
  if (preferredRoute) {
    driverState.selectedRouteId = preferredRoute.id;
  }

  renderDriverSummary(payload.summary);
  renderDriverStatusActions(payload.status_options, payload.driver?.status);
  renderDriverProfile(payload.driver);
  renderDriverVehicle(payload.vehicle);
  renderDriverIncidents(payload.incidents || []);
  renderDriverRoadAlerts(payload.road_alerts || preferredRoute?.road_alerts || []);
  renderCurrentRoute(preferredRoute);
  renderDriverRoutes(payload.routes);
  updateDriverVehicleMarker(payload.vehicle);
  syncDriverStations(payload.vehicle, payload.charging_stations);
  syncDriverRoadAlertMarkers(payload.road_alerts || preferredRoute?.road_alerts || []);
  showDriverRoute(preferredRoute);
  if (driverState.navigationMode) {
    driverState.firstPersonMode = true;
    followVehicleCamera(payload.vehicle, true);
  }
  updateMapModeButtons();
  const chargingProposal = activeChargingProposal(preferredRoute);
  if (chargingProposal) {
    driverAlert("Низький заряд: перевірте пропозицію зміни маршруту в блоці поточного рейсу.", true);
  } else if (preferredRoute?.route_assessment?.weather_warning) {
    driverAlert(preferredRoute.route_assessment.weather_warning_text || "На маршруті зараз погіршені погодні умови.", true);
  } else {
    driverAlert("");
  }
  void maybeAutoReroute(preferredRoute);
}

async function submitDriverIncident() {
  const incidentType = document.getElementById("driver-incident-type")?.value || "sos";
  const message = document.getElementById("driver-incident-message")?.value?.trim() || "";
  const payload = await driverApi("/api/driver/incidents/sos", {
    method: "POST",
    body: JSON.stringify({
      incident_type: incidentType,
      message,
      severity: incidentType === "sos" ? "critical" : "high",
    }),
  });

  if (driverState.payload) {
    driverState.payload.incidents = payload.incidents || [];
    driverState.payload.summary = {
      ...(driverState.payload.summary || {}),
      active_incident_count: (payload.incidents || []).filter((item) => item.status !== "resolved").length,
    };
  }
  renderDriverIncidents(payload.incidents || []);
  renderDriverSummary(driverState.payload?.summary || {});
  const messageField = document.getElementById("driver-incident-message");
  if (messageField) messageField.value = "";
  driverAlert(payload.message || "Аварійний виклик відправлено.");
}

async function loadDriverDashboard() {
  const payload = await driverApi("/api/driver/dashboard");
  applyDriverPayload(payload);
}

function setupDriverSocket() {
  if (driverState.socket) return;
  driverState.socket = io("/fleet", { auth: { token: driverState.token } });

  driverState.socket.on("connect", () => {
    const badge = document.getElementById("driver-live-status");
    if (badge) badge.textContent = "Онлайн";
  });

  driverState.socket.on("disconnect", () => {
    const badge = document.getElementById("driver-live-status");
    if (badge) badge.textContent = "Оновлення за таймером";
  });

  driverState.socket.on("telemetry_update", (payload) => {
    const vehicle = driverState.payload?.vehicle;
    if (!vehicle || payload.vehicle?.id !== vehicle.id) return;

    driverState.payload.vehicle = payload.vehicle;
    renderDriverVehicle(driverState.payload.vehicle);
    updateDriverVehicleMarker(driverState.payload.vehicle);
    followVehicleCamera(driverState.payload.vehicle);
  });

  driverState.socket.on("incident_update", ({ incident }) => {
    const driverId = driverState.payload?.driver?.id;
    if (!incident || !driverId || incident.driver_id !== driverId) return;

    const incidents = [...(driverState.payload?.incidents || [])];
    const existingIndex = incidents.findIndex((item) => item.id === incident.id);
    if (existingIndex >= 0) {
      incidents.splice(existingIndex, 1, incident);
    } else {
      incidents.unshift(incident);
    }
    incidents.sort((left, right) => new Date(right.created_at).getTime() - new Date(left.created_at).getTime());
    driverState.payload.incidents = incidents.slice(0, 8);
    driverState.payload.summary = {
      ...(driverState.payload.summary || {}),
      active_incident_count: driverState.payload.incidents.filter((item) => item.status !== "resolved").length,
    };
    renderDriverIncidents(driverState.payload.incidents);
    renderDriverSummary(driverState.payload.summary);
    driverAlert(
      incident.status === "acknowledged"
        ? "Диспетчер підтвердив аварійний виклик."
        : (incident.status === "resolved" ? "Інцидент закрито диспетчером." : "Аварійний виклик зареєстровано."),
      incident.status !== "resolved",
    );
  });
}

async function initDriverDashboard() {
  if (driverState.user?.role !== "driver") {
    window.location.href = window.APP_CONFIG.urls.dashboard;
    return;
  }

  ensureDriverMap();
  if (driverState.map && !driverState.map.isStyleLoaded()) {
    await new Promise((resolve) => driverState.map.on("load", resolve));
  }
  bindDriverMapHud();
  await loadDriverDashboard();
  setupDriverSocket();

  document.getElementById("driver-refresh-btn")?.addEventListener("click", async () => {
    try {
      await loadDriverDashboard();
    } catch (error) {
      driverAlert(error.message, true);
    }
  });

  document.getElementById("driver-sos-btn")?.addEventListener("click", async () => {
    try {
      await submitDriverIncident();
    } catch (error) {
      driverAlert(error.message, true);
    }
  });

  if (driverState.refreshTimer) window.clearInterval(driverState.refreshTimer);
  driverState.refreshTimer = window.setInterval(async () => {
    try {
      await loadDriverDashboard();
    } catch (_) {
      // Leave the previous state visible if refresh fails.
    }
  }, 10000);
}

window.addEventListener("load", async () => {
  if (window.APP_CONFIG.pageKey !== "driver") return;
  try {
    await initDriverDashboard();
  } catch (error) {
    driverAlert(error.message, true);
  }
});
