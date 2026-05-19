function renderRouteInsights(assessment) {
  const target = document.getElementById("route-builder-insights");
  if (!target) return;

  if (!assessment) {
    target.innerHTML = "";
    return;
  }

  const factors = (assessment.factors || []).length
    ? assessment.factors.map((factor) => `<span class="mini-chip">${factor}</span>`).join("")
    : "<span class='mini-chip'>Критичних факторів не виявлено</span>";

  const weatherWarningMarkup = assessment.weather_warning
    ? `<div class="route-warning-box route-warning-soft">
         <strong>Попередження про погоду</strong>
         <small>${assessment.weather_warning_text || "На маршруті зараз погіршені погодні умови."}</small>
       </div>`
    : "";
  const autoRerouteMarkup = assessment.auto_reroute_recommended
    ? `<div class="route-warning-box">
         <strong>Автоматична перебудова маршруту</strong>
         <small>${assessment.auto_reroute_message || "Система рекомендує шукати альтернативний шлях."}</small>
       </div>`
    : "";
  const risk = routeRiskInfo(assessment);
  const energyPlan = assessment.energy_analysis;
  const energyMarkup = energyPlan
    ? `
      <div class="route-warning-box route-warning-soft">
        <strong>Енергоспоживання</strong>
        <small>${energyPlan.summary || "Оцінка енергоспоживання готова."}</small>
        <small>Поточний заряд: ${Number(energyPlan.current_charge_percent || 0).toFixed(1)}% · Запас ходу: ${Number(energyPlan.safe_range_km || 0).toFixed(1)} км</small>
        ${energyPlan.charging_stop_station ? `<small>Рекомендована зарядка: ${energyPlan.charging_stop_station.name}</small>` : ""}
      </div>
    `
    : "";

  target.innerHTML = `
    <article class="route-insight-card">
      <div class="row-head">
        <strong>Оцінка маршруту</strong>
        <span class="status-pill ${risk.className}">Ризик: ${risk.label}</span>
      </div>
      <small>Погода зараз: ${assessment.current_weather_summary || "Погодні дані ще не завантажено."}</small>
      <div class="route-insight-meta">
        <span class="muted">Стан дороги: ${assessment.road_status_label || "невідомий"}</span>
        <span class="muted">Час у дорозі: ${formatDurationMinutes(assessment.estimated_duration_minutes)}</span>
        <span class="muted">Оновлено: ${formatDateTime(assessment.weather_updated_at)}</span>
      </div>
      <p class="helper">Оцінка маршруту оновлюється автоматично з урахуванням поточних умов.</p>
      ${energyMarkup}
      ${weatherWarningMarkup}
      ${autoRerouteMarkup}
      <div class="route-factor-list">${factors}</div>
    </article>
  `;
}

function defaultPlaceholderForField(field) {
  const entityKey = window.APP_CONFIG.entityKey;
  const placeholders = {
    username: "Наприклад, admin_user",
    email: "Наприклад, user@fleet.local",
    password: state.editingId ? "Залиште порожнім, щоб не змінювати" : "Введіть пароль",
    registration_number: "Наприклад, АА1234КІ",
    model: "Наприклад, Ford Transit",
    category: "Наприклад, вантажний",
    battery_capacity_kwh: "Наприклад, 62",
    odometer_km: "Наприклад, 18500",
    full_name: "Наприклад, Іван Петренко",
    license_number: "Наприклад, DRV001234",
    phone: "Наприклад, +380671112233",
    assigned_vehicle_id: "Наприклад, 1",
    name: entityKey === "routes"
      ? "Наприклад, Київ - Львів"
      : entityKey === "charging-stations"
        ? "Наприклад, ЕкоЗаряд Львів Центр"
        : "Наприклад, Плановий запис",
    vehicle_id: "Наприклад, 1",
    driver_id: "Наприклад, 2",
    origin_name: "Наприклад, Майдан Незалежності, Київ",
    destination_name: "Наприклад, Лівобережна, Київ",
    planned_distance_km: "Розраховується автоматично",
    service_type: "Наприклад, Заміна масла",
    notes: "Наприклад, перевірити гальмівну систему",
    latitude: "Наприклад, 50.4501",
    longitude: "Наприклад, 30.5234",
    connector_type: "Наприклад, CCS / Type 2",
    power_kw: "Наприклад, 120",
  };
  return placeholders[field.name] || "";
}

function selectLocalizationGroup(fieldName) {
  if (fieldName === "role") return "user_role";
  if (fieldName === "category") return "vehicle_category";
  if (fieldName === "fuel_type") return "fuel_type";
  if (fieldName === "availability_status") return "charging_status";
  if (fieldName !== "status") return null;

  const groups = {
    users: "user_role",
    vehicles: "vehicle_status",
    drivers: "driver_status",
    routes: "route_status",
    maintenance: "maintenance_status",
    "charging-stations": "charging_status",
  };
  return groups[window.APP_CONFIG.entityKey] || null;
}

function fieldInput(field) {
  if (field.type === "select") {
    const group = selectLocalizationGroup(field.name);
    return `
      <select
        name="${field.name}"
        ${fieldIsRequired(field) ? "required" : ""}
        ${field.hidden ? 'tabindex="-1"' : ''}
        aria-describedby="${fieldErrorId(field.name)}"
      >
        <option value="">${field.placeholder || "Оберіть значення"}</option>
        ${field.options.map((option) => `<option value="${option}">${group ? localizeEnum(group, option) : option}</option>`).join("")}
      </select>
    `;
  }
  const placeholder = field.placeholder || defaultPlaceholderForField(field);
  return `
    <input
      name="${field.name}"
      type="${field.hidden ? "hidden" : (field.type || "text")}"
      ${fieldIsRequired(field) && !field.hidden ? "required" : ""}
      ${field.step ? `step="${field.step}"` : ""}
      ${field.readonly ? "readonly" : ""}
      ${placeholder ? `placeholder="${placeholder}"` : ""}
      aria-describedby="${fieldErrorId(field.name)}"
    />
  `;
}

function renderForm(config) {
  const form = document.getElementById("entity-form");
  if (!form) return;
  form.innerHTML = [
    `
      <div class="form-note">
        Поля з <span class="required-mark" aria-hidden="true">*</span> обов'язкові для збереження.
      </div>
    `,
    ...config.fields.map((field) => `
      <label class="field ${field.hidden ? "hidden-field" : ""}" data-field-name="${field.name}">
        ${fieldLabelMarkup(field)}
        ${fieldInput(field)}
        <small id="${fieldErrorId(field.name)}" class="field-error" aria-live="polite"></small>
      </label>
    `),
    `
      <div class="form-actions">
        <button type="submit">${state.editingId ? "Зберегти зміни" : "Додати запис"}</button>
        <button id="cancel-edit" class="button ghost" type="button">Скасувати редагування</button>
      </div>
    `,
  ].join("");
  bindFieldValidation(config, form);
  document.getElementById("cancel-edit")?.addEventListener("click", () => resetForm(config));
}
function normalizePayload(config, formData) {
  const payload = {};
  config.fields.forEach((field) => {
    let value = formData.get(field.name);
    if (value === "") value = null;
    if (field.type === "number" && value !== null) value = Number(value);
    if (field.type === "datetime-local" && value) value = new Date(value).toISOString();
    payload[field.name] = value;
  });
  return payload;
}

function inputDateTime(value) {
  return value ? value.slice(0, 16) : "";
}

function routeBuilderStatus(message, isError = false) {
  const badge = document.getElementById("route-builder-status");
  if (!badge) return;
  badge.textContent = message;
  badge.classList.toggle("live", !isError);
  badge.classList.toggle("error", Boolean(isError));
}

function ensureRouteBuilderMap() {
  const mapNode = document.getElementById("route-builder-map");
  if (!mapNode || state.routeBuilder.map) return;

  state.routeBuilder.map = new maplibregl.Map({
    container: "route-builder-map",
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
    zoom: 11,
  });

  state.routeBuilder.map.addControl(new maplibregl.NavigationControl(), "top-right");
  state.routeBuilder.map.on("load", () => {
    state.routeBuilder.map.addSource("route-builder-source", {
      type: "geojson",
      data: { type: "FeatureCollection", features: [] },
    });
    state.routeBuilder.map.addLayer({
      id: "route-builder-outline",
      type: "line",
      source: "route-builder-source",
      paint: { "line-color": "#ffffff", "line-width": 8, "line-opacity": 0.95 },
    });
    state.routeBuilder.map.addLayer({
      id: "route-builder-line",
      type: "line",
      source: "route-builder-source",
      paint: { "line-color": "#1266b0", "line-width": 5, "line-opacity": 0.95 },
    });
    state.routeBuilder.sourceReady = true;
  });
}

function updateRouteBuilderGeometry(coordinates = []) {
  if (!state.routeBuilder.map || !state.routeBuilder.sourceReady) return;
  const source = state.routeBuilder.map.getSource("route-builder-source");
  if (!source) return;

  const features = coordinates.length
    ? [{
        type: "Feature",
        geometry: { type: "LineString", coordinates },
        properties: {},
      }]
    : [];

  source.setData({ type: "FeatureCollection", features });
}

function setRouteBuilderMarker(key, coordinates, color) {
  if (!state.routeBuilder.map || !coordinates) return;
  let marker = state.routeBuilder[key];
  if (!marker) {
    const isStart = key === "startMarker";
    const isCharging = key === "chargingMarker";
    const element = createMapMarkerElement(
      isCharging ? "charging" : (isStart ? "route-start" : "route-end"),
      {
        glyph: isCharging ? "⚡" : (isStart ? "A" : "B"),
        title: isCharging ? "Проміжна зарядна станція" : (isStart ? "Початкова точка" : "Кінцева точка"),
      },
    );
    marker = new maplibregl.Marker({ element, anchor: "center" }).setLngLat(coordinates).addTo(state.routeBuilder.map);
    state.routeBuilder[key] = marker;
    return;
  }
  marker.setLngLat(coordinates);
}

function clearRouteBuilderMarker(key) {
  const marker = state.routeBuilder[key];
  if (!marker) return;
  marker.remove();
  state.routeBuilder[key] = null;
}

function fitRouteBuilder(coordinates = []) {
  if (!state.routeBuilder.map || !coordinates.length) return;
  const bounds = new maplibregl.LngLatBounds();
  coordinates.forEach((point) => bounds.extend(point));
  state.routeBuilder.map.fitBounds(bounds, { padding: 50, maxZoom: 14 });
}

function routePreviewCoordinatesFromItem(item) {
  if (Array.isArray(item.geometry_coordinates) && item.geometry_coordinates.length) {
    return item.geometry_coordinates;
  }

  const hasExplicitCoordinates =
    Number.isFinite(Number(item.start_longitude)) &&
    Number.isFinite(Number(item.start_latitude)) &&
    Number.isFinite(Number(item.end_longitude)) &&
    Number.isFinite(Number(item.end_latitude));

  if (!hasExplicitCoordinates) {
    return [];
  }

  return [
    [Number(item.start_longitude), Number(item.start_latitude)],
    [Number(item.end_longitude), Number(item.end_latitude)],
  ];
}

function showSavedRoutePreview(item) {
  if (window.APP_CONFIG.entityKey !== "routes") return;
  ensureRouteBuilderMap();

  const geometry = routePreviewCoordinatesFromItem(item);
  if (!geometry.length) {
    routeBuilderStatus("Для цього маршруту немає даних для перегляду.", true);
    renderRouteInsights(null);
    return;
  }

  const startPoint = geometry[0];
  const endPoint = geometry[geometry.length - 1];
  state.routeBuilder.previewRoute = {
    startPoint,
    endPoint,
    geometry,
    distanceKm: Number(item.planned_distance_km || 0),
    routeAssessment: item.route_assessment || null,
  };

  updateRouteBuilderGeometry(geometry);
  renderRouteInsights(item.route_assessment || null);
  setRouteBuilderMarker("startMarker", startPoint, "#0d7c6d");
  setRouteBuilderMarker("endMarker", endPoint, "#c44e35");

  const chargingStop = item.route_assessment?.energy_analysis?.charging_stop_station || null;
  if (chargingStop) {
    setRouteBuilderMarker("chargingMarker", [chargingStop.longitude, chargingStop.latitude], "#1266b0");
  } else {
    clearRouteBuilderMarker("chargingMarker");
  }

  fitRouteBuilder(geometry);
  routeBuilderStatus(`Перегляд маршруту: ${item.name || `${item.origin_name} - ${item.destination_name}`}`, false);

  document.querySelector(".route-builder-panel")?.scrollIntoView({
    behavior: "smooth",
    block: "start",
  });
}

function setRouteFormCoordinates(startPoint, endPoint, distanceKm) {
  const form = document.getElementById("entity-form");
  if (!form) return;
  form.querySelector('[name="start_latitude"]').value = startPoint[1];
  form.querySelector('[name="start_longitude"]').value = startPoint[0];
  form.querySelector('[name="end_latitude"]').value = endPoint[1];
  form.querySelector('[name="end_longitude"]').value = endPoint[0];
  form.querySelector('[name="planned_distance_km"]').value = distanceKm.toFixed(1);
}

async function previewRouteByAddresses(origin, destination, vehicleId = null) {
  const response = await api("/api/routes/preview", {
    method: "POST",
    body: JSON.stringify({
      origin_name: origin,
      destination_name: destination,
      vehicle_id: vehicleId || null,
    }),
  });
  return {
    startPoint: response.start_point,
    endPoint: response.end_point,
    geometry: response.geometry || [response.start_point, response.end_point],
    distanceKm: Number(response.distance_km || 0),
    durationSeconds: response.duration_seconds == null ? null : Number(response.duration_seconds),
    fallback: Boolean(response.fallback),
    startLabel: response.start_label,
    endLabel: response.end_label,
    routeAssessment: response.route_assessment || null,
    chargingStop: response.route_assessment?.energy_analysis?.charging_stop_station || null,
  };
}

async function refreshRoutePreview() {
  const form = document.getElementById("entity-form");
  if (!form || window.APP_CONFIG.entityKey !== "routes") return;

  const origin = form.querySelector('[name="origin_name"]')?.value?.trim();
  const destination = form.querySelector('[name="destination_name"]')?.value?.trim();
  const originInput = form.querySelector('[name="origin_name"]');
  const destinationInput = form.querySelector('[name="destination_name"]');
  const vehicleInput = form.querySelector('[name="vehicle_id"]');
  const distanceInput = form.querySelector('[name="planned_distance_km"]');
  const vehicleId = vehicleInput?.value || null;
  if (!origin || !destination) {
    routeBuilderStatus("Введіть адреси для побудови маршруту", false);
    updateRouteBuilderGeometry([]);
    clearRouteBuilderMarker("chargingMarker");
    renderRouteInsights(null);
    if (originInput) clearFieldError(originInput);
    if (destinationInput) clearFieldError(destinationInput);
    return;
  }

  const previewKey = `${origin.toLowerCase()} -> ${destination.toLowerCase()} :: ${vehicleId || "none"}`;
  if (state.routeBuilder.lastRequestedKey === previewKey) {
    return;
  }
  state.routeBuilder.lastRequestedKey = previewKey;

  routeBuilderStatus("Будую маршрут...", false);
  const preview = await previewRouteByAddresses(origin, destination, vehicleId);
  state.routeBuilder.lastCompletedKey = previewKey;

  state.routeBuilder.previewRoute = {
    startPoint: preview.startPoint,
    endPoint: preview.endPoint,
    geometry: preview.geometry,
    distanceKm: preview.distanceKm,
    durationSeconds: preview.durationSeconds,
    routeAssessment: preview.routeAssessment,
    chargingStop: preview.chargingStop,
  };

  setRouteFormCoordinates(preview.startPoint, preview.endPoint, preview.distanceKm);
  updateRouteBuilderGeometry(preview.geometry);
  renderRouteInsights(preview.routeAssessment);
  setRouteBuilderMarker("startMarker", preview.startPoint, "#0d7c6d");
  setRouteBuilderMarker("endMarker", preview.endPoint, "#c44e35");
  if (preview.chargingStop) {
    setRouteBuilderMarker("chargingMarker", [preview.chargingStop.longitude, preview.chargingStop.latitude], "#1266b0");
  } else {
    clearRouteBuilderMarker("chargingMarker");
  }
  if (originInput) clearFieldError(originInput);
  if (destinationInput) clearFieldError(destinationInput);
  if (distanceInput) clearFieldError(distanceInput);
  if (!state.routeBuilder.hasAutoFocused) {
    fitRouteBuilder(preview.geometry);
    state.routeBuilder.hasAutoFocused = true;
  }
  routeBuilderStatus(routePreviewStatusText(preview), false);
}

function queueRoutePreview() {
  window.clearTimeout(state.routeBuilder.debounceId);
  state.routeBuilder.debounceId = window.setTimeout(() => {
    refreshRoutePreview().catch((error) => {
      state.routeBuilder.lastRequestedKey = "";
      const form = document.getElementById("entity-form");
      if (form) applyApiErrorsToForm(CRUD_CONFIG.routes, form, error.message);
      routeBuilderStatus(error.message || "Не вдалося побудувати маршрут", true);
      showAlert(error.message || "Не вдалося побудувати маршрут", true);
    });
  }, 1100);
}

function bindRouteBuilder(config) {
  if (window.APP_CONFIG.entityKey !== "routes") return;
  ensureRouteBuilderMap();

  const form = document.getElementById("entity-form");
  if (!form) return;
  const originInput = form.querySelector('[name="origin_name"]');
  const destinationInput = form.querySelector('[name="destination_name"]');
  const distanceInput = form.querySelector('[name="planned_distance_km"]');
  const vehicleInput = form.querySelector('[name="vehicle_id"]');

  if (distanceInput) distanceInput.placeholder = "Розраховується автоматично";
  [originInput, destinationInput].forEach((input) => {
    if (!input) return;
    input.addEventListener("input", queueRoutePreview);
    input.addEventListener("blur", queueRoutePreview);
  });
  if (vehicleInput) {
    vehicleInput.addEventListener("input", queueRoutePreview);
    vehicleInput.addEventListener("blur", queueRoutePreview);
  }

  const startLatitude = form.querySelector('[name="start_latitude"]')?.value;
  const startLongitude = form.querySelector('[name="start_longitude"]')?.value;
  const endLatitude = form.querySelector('[name="end_latitude"]')?.value;
  const endLongitude = form.querySelector('[name="end_longitude"]')?.value;

  if (startLatitude && startLongitude && endLatitude && endLongitude) {
    const startPoint = [Number(startLongitude), Number(startLatitude)];
    const endPoint = [Number(endLongitude), Number(endLatitude)];
    const origin = originInput?.value?.trim();
    const destination = destinationInput?.value?.trim();
    const vehicleId = form.querySelector('[name="vehicle_id"]')?.value || null;
    const previewPromise = origin && destination
      ? previewRouteByAddresses(origin, destination, vehicleId)
      : Promise.resolve({ geometry: [startPoint, endPoint], distanceKm: 0, fallback: true });

    previewPromise
      .then((preview) => {
        updateRouteBuilderGeometry(preview.geometry);
        renderRouteInsights(preview.routeAssessment);
        setRouteBuilderMarker("startMarker", startPoint, "#0d7c6d");
        setRouteBuilderMarker("endMarker", endPoint, "#c44e35");
        if (preview.chargingStop) {
          setRouteBuilderMarker("chargingMarker", [preview.chargingStop.longitude, preview.chargingStop.latitude], "#1266b0");
        } else {
          clearRouteBuilderMarker("chargingMarker");
        }
        if (!state.routeBuilder.hasAutoFocused) {
          fitRouteBuilder(preview.geometry);
          state.routeBuilder.hasAutoFocused = true;
        }
        const distanceValue = Number(form.querySelector('[name="planned_distance_km"]')?.value || preview.distanceKm || 0);
        routeBuilderStatus(
          routePreviewStatusText({
            ...preview,
            distanceKm: distanceValue,
          }),
          false,
        );
      })
      .catch(() => {
        updateRouteBuilderGeometry([startPoint, endPoint]);
        renderRouteInsights(null);
        clearRouteBuilderMarker("chargingMarker");
      });
  }
}

function ensureManagementMap() {
  const mapNode = document.getElementById("entity-map");
  if (!mapNode || state.managementMap.map) return;

  state.managementMap.map = new maplibregl.Map({
    container: "entity-map",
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
    zoom: 11,
  });

  state.managementMap.map.addControl(new maplibregl.NavigationControl(), "top-right");
}

function renderChargingStationMap(items, focusId = null) {
  if (window.APP_CONFIG.entityKey !== "charging-stations") return;
  ensureManagementMap();
  if (!state.managementMap.map) return;

  const activeIds = new Set();
  const bounds = new maplibregl.LngLatBounds();
  let hasData = false;
  let focusStation = null;

  items.forEach((station) => {
    activeIds.add(station.id);
    const coordinates = [station.longitude, station.latitude];
    if (focusId === station.id) focusStation = station;
    bounds.extend(coordinates);
    hasData = true;

    const popupHtml = `
      <strong>${station.name}</strong><br>
      Конектор: ${station.connector_type || "—"}<br>
      Потужність: ${station.power_kw ?? "-"} кВт<br>
      Статус: ${localizeEnum("charging_status", station.availability_status)}
    `;

    let marker = state.managementMap.markers.get(station.id);
    if (!marker) {
      const element = createMapMarkerElement("charging", {
        glyph: "&#9889;",
        title: station.name,
      });
      marker = new maplibregl.Marker({ element, anchor: "center" })
        .setLngLat(coordinates)
        .setPopup(new maplibregl.Popup({ offset: 20, closeButton: false }).setHTML(popupHtml))
        .addTo(state.managementMap.map);
      state.managementMap.markers.set(station.id, marker);
    } else {
      marker.setLngLat(coordinates);
      marker.getPopup().setHTML(popupHtml);
      marker.getElement().title = station.name;
    }
  });

  Array.from(state.managementMap.markers.entries()).forEach(([id, marker]) => {
    if (activeIds.has(id)) return;
    marker.remove();
    state.managementMap.markers.delete(id);
  });

  if (focusStation) {
    state.managementMap.map.flyTo({ center: [focusStation.longitude, focusStation.latitude], zoom: 14, essential: true });
    const marker = state.managementMap.markers.get(focusStation.id);
    if (marker?.getPopup()) marker.togglePopup();
  } else if (hasData) {
    state.managementMap.map.fitBounds(bounds, { padding: 50, maxZoom: 7 });
  }
}

function bindCrudForm(config) {
  const form = document.getElementById("entity-form");
  if (!form) return;
  form.onsubmit = async (event) => {
    event.preventDefault();
    try {
      showAlert("");
      if (!validateForm(config, form)) {
        showAlert("Перевірте форму: є незаповнені або некоректні поля.", true);
        return;
      }

      if (window.APP_CONFIG.entityKey === "routes") {
        const hasCoordinates =
          form.querySelector('[name="start_latitude"]')?.value &&
          form.querySelector('[name="start_longitude"]')?.value &&
          form.querySelector('[name="end_latitude"]')?.value &&
          form.querySelector('[name="end_longitude"]')?.value;
        if (!hasCoordinates) {
          await refreshRoutePreview();
          const distanceInput = form.querySelector('[name="planned_distance_km"]');
          validateField(config, form.querySelector('[name="origin_name"]'));
          validateField(config, form.querySelector('[name="destination_name"]'));
          validateField(config, distanceInput);
          const coordinatesReady =
            form.querySelector('[name="start_latitude"]')?.value &&
            form.querySelector('[name="start_longitude"]')?.value &&
            form.querySelector('[name="end_latitude"]')?.value &&
            form.querySelector('[name="end_longitude"]')?.value;
          if (!coordinatesReady) {
            showAlert("Не вдалося побудувати маршрут. Перевірте адреси.", true);
            return;
          }
        }
      }
        const payload = normalizePayload(config, new FormData(form));
        const method = state.editingId ? "PUT" : "POST";
        const url = state.editingId ? `${config.endpoint}/${state.editingId}` : config.endpoint;
        await api(url, { method, body: JSON.stringify(payload) });
        const successMessage =
          window.APP_CONFIG.entityKey === "routes"
            ? (state.editingId ? "Маршрут успішно оновлено." : "Маршрут успішно додано.")
            : (state.editingId ? "Зміни збережено." : "Запис додано.");
        showAlert(successMessage);
        if (window.APP_CONFIG.entityKey === "routes") {
          routeBuilderStatus(successMessage, false);
        }
        resetForm(config);
        await loadCrudData(config);
      } catch (error) {
      applyApiErrorsToForm(config, form, error.message);
      showAlert(error.message, true);
    }
  };
}

function localizeCrudColumnValue(entityKey, columnKey, value) {
  if (value == null || value === "") return value;
  if (columnKey === "role") return localizeEnum("user_role", value);
  if (columnKey === "category") return localizeEnum("vehicle_category", value);
  if (columnKey === "fuel_type") return localizeEnum("fuel_type", value);
  if (columnKey === "availability_status") return localizeEnum("charging_status", value);
  if (columnKey !== "status") return value;

  const groups = {
    users: "user_role",
    vehicles: "vehicle_status",
    drivers: "driver_status",
    routes: "route_status",
    maintenance: "maintenance_status",
    "charging-stations": "charging_status",
  };
  return localizeEnum(groups[entityKey], value);
}

function renderTable(config, items) {
  const head = document.getElementById("table-head");
  const body = document.getElementById("table-body");
  const count = document.getElementById("table-count");
  if (!head || !body || !count) return;
  const searchTerm = document.getElementById("table-search")?.value || "";
  const visibleItems = items.filter((item) =>
    matchesSearchTerm(
      config.columns.map((column) => localizeCrudColumnValue(window.APP_CONFIG.entityKey, column.key, item[column.key])),
      searchTerm,
    ),
  );
  head.innerHTML = `
    <tr>
      ${config.columns.map((column) => `<th>${column.label}</th>`).join("")}
      <th>Дія</th>
    </tr>
  `;
  body.innerHTML = visibleItems.length
    ? visibleItems.map((item) => `
    <tr>
      ${config.columns.map((column) => {
        const value = item[column.key];
        const localizedValue = localizeCrudColumnValue(window.APP_CONFIG.entityKey, column.key, value);
        const rendered = column.format ? column.format(value) : localizedValue ?? "—";
        return `<td>${rendered}</td>`;
      }).join("")}
      <td>
        <div class="table-actions">
          ${window.APP_CONFIG.entityKey === "routes" ? `<button class="mini-btn ghost" type="button" data-preview-id="${item.id}"> Перегляд </button>` : ""}
          <button class="mini-btn ghost" type="button" data-edit-id="${item.id}">Редагувати</button>
          <button class="mini-btn danger" type="button" data-delete-id="${item.id}">Видалити</button>
        </div>
      </td>
    </tr>
  `).join("")
    : `<tr><td colspan="${config.columns.length + 1}">За вашим запитом записи не знайдено.</td></tr>`;
  count.textContent = visibleItems.length === items.length ? String(items.length) : `${visibleItems.length}/${items.length}`;
}

function populateForm(config, item) {
  const form = document.getElementById("entity-form");
  state.editingId = item.id;
  document.getElementById("edit-mode-badge")?.classList.remove("hidden");
  renderForm(config);
  config.fields.forEach((field) => {
    const input = form.querySelector(`[name="${field.name}"]`);
    if (!input) return;
    if (field.name === "password") {
      input.value = "";
      return;
    }
    let value = item[field.name];
    if (field.type === "datetime-local") value = inputDateTime(value);
    input.value = value ?? "";
  });
  bindRouteBuilder(config);
  bindCrudForm(config);
}

function resetForm(config) {
  state.editingId = null;
  document.getElementById("edit-mode-badge")?.classList.add("hidden");
  state.routeBuilder.hasAutoFocused = false;
  state.routeBuilder.previewRoute = null;
  state.routeBuilder.lastRequestedKey = "";
  state.routeBuilder.lastCompletedKey = "";
  clearRouteBuilderMarker("chargingMarker");
  renderForm(config);
  bindRouteBuilder(config);
  if (window.APP_CONFIG.entityKey === "charging-stations") ensureManagementMap();
  bindCrudForm(config);
  renderRouteInsights(null);
  showAlert("");
}

async function loadCrudData(config) {
  const items = await api(config.endpoint);
  state.crudItems = items;
  renderTable(config, items);
  if (window.APP_CONFIG.entityKey === "charging-stations") {
    renderChargingStationMap(items);
  }
  document.querySelectorAll("[data-edit-id]").forEach((button) => {
    button.addEventListener("click", () => {
      const item = items.find((entry) => entry.id === Number(button.dataset.editId));
      if (item) {
        populateForm(config, item);
        if (window.APP_CONFIG.entityKey === "charging-stations") {
          renderChargingStationMap(items, item.id);
        }
      }
    });
  });
  document.querySelectorAll("[data-preview-id]").forEach((button) => {
    button.addEventListener("click", () => {
      const item = items.find((entry) => entry.id === Number(button.dataset.previewId));
      if (item) {
        showSavedRoutePreview(item);
      }
    });
  });
  document.querySelectorAll("[data-delete-id]").forEach((button) => {
    button.addEventListener("click", async () => {
      if (!window.confirm("Справді видалити запис?")) return;
      try {
        await api(config.deleteUrl(Number(button.dataset.deleteId)), { method: "DELETE" });
        showAlert("Запис видалено.");
        await loadCrudData(config);
      } catch (error) {
        showAlert(error.message, true);
      }
    });
  });
}

async function initCrudPage() {
  const config = CRUD_CONFIG[window.APP_CONFIG.entityKey];
  if (!config) return;
  renderForm(config);
  bindRouteBuilder(config);
  if (window.APP_CONFIG.entityKey === "charging-stations") ensureManagementMap();
  bindCrudForm(config);
  document.getElementById("form-reset")?.addEventListener("click", () => resetForm(config));
  document.getElementById("table-refresh")?.addEventListener("click", () => loadCrudData(config));
  document.getElementById("table-search")?.addEventListener("input", () => renderTable(config, state.crudItems));
  await loadCrudData(config);
}
