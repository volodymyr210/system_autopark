const state = {
  token: localStorage.getItem("fleet_token") || "",
  user: JSON.parse(localStorage.getItem("fleet_user") || "null"),
  editingId: null,
  map: null,
  socket: null,
  vehicles: [],
  routes: [],
  telemetryFeed: [],
  persistedTelemetryFeed: [],
  telemetryRenderTimer: null,
  telemetryLastRenderedAt: 0,
  dashboardRefreshTimer: null,
  liveFallbackTimer: null,
  chargingStations: [],
  roadAlerts: [],
  incidents: [],
  activeRouteId: null,
  crudItems: [],
  routeGeometryCache: new Map(),
  routeRefreshTimer: null,
  markers: new Map(),
  routeEndMarker: null,
  chargingMarkers: new Map(),
  roadAlertMarkers: new Map(),
  managementMap: {
    map: null,
    markers: new Map(),
  },
  routeBuilder: {
    map: null,
    startMarker: null,
    endMarker: null,
    chargingMarker: null,
    debounceId: null,
    lastRequestedKey: "",
    lastCompletedKey: "",
    previewRoute: null,
    sourceReady: false,
    hasAutoFocused: false,
  },
};

function formatDateTime(value) {
  if (!value) return "—";
  return new Date(value).toLocaleString("uk-UA");
}

function formatCoordinates(latitude, longitude) {
  if (latitude == null || longitude == null) return "-";
  return `${Number(latitude).toFixed(5)}, ${Number(longitude).toFixed(5)}`;
}

function formatEnergyValue(source, fuelType = null) {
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

function normalizedSearchValue(value) {
  return String(value ?? "")
    .toLowerCase()
    .replace(/\s+/g, " ")
    .trim();
}

function matchesSearchTerm(values, term) {
  const normalizedTerm = normalizedSearchValue(term);
  if (!normalizedTerm) return true;
  return values.some((value) => normalizedSearchValue(value).includes(normalizedTerm));
}

const ENUM_LABELS = {
  user_role: {
    admin: "адміністратор",
    dispatcher: "диспетчер",
    driver: "водій",
  },
  vehicle_category: {
    cargo: "вантажний",
    passenger: "пасажирський",
    service: "службовий",
    special: "спеціальний",
  },
  fuel_type: {
    diesel: "дизель",
    petrol: "бензин",
    electric: "електро",
  },
  vehicle_status: {
    active: "активний",
    idle: "очікує",
    maintenance: "обслуговування",
    offline: "поза мережею",
  },
  driver_status: {
    available: "доступний",
    on_trip: "у рейсі",
    on_break: "перерва",
    delay: "затримка",
    offline: "поза мережею",
  },
  route_status: {
    planned: "заплановано",
    in_progress: "у дорозі",
    completed: "завершено",
  },
  maintenance_status: {
    scheduled: "заплановано",
    overdue: "не пройдено",
    completed: "пройдено",
  },
  charging_status: {
    available: "доступна",
    busy: "зайнята",
    maintenance: "обслуговування",
  },
};

function localizeEnum(group, value) {
  if (value == null || value === "") return "—";
  return ENUM_LABELS[group]?.[value] || value;
}

function maintenanceStatusInfo(value, options = {}) {
  const isOverdue = Boolean(options.isOverdue);
  if (isOverdue || value === "overdue" || value === "не пройдено") {
    return { label: "не пройдено", className: "error" };
  }
  if (value === "completed" || value === "пройдено") {
    return { label: "пройдено", className: "live" };
  }
  return { label: "заплановано", className: "warning" };
}

function routeRiskInfo(assessment = {}) {
  const score = Math.max(0, Number(assessment?.score ?? 0));
  if (score <= 0) return { label: "немає", className: "" };
  if (score < 20) return { label: "малий", className: "" };
  if (score < 45) return { label: "середній", className: "live" };
  if (score < 70) return { label: "високий", className: "warning" };
  return { label: "критичний", className: "error" };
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

function routeWeatherShort(assessment) {
  return assessment?.current_weather_summary || "Погодні дані недоступні";
}

function formatDurationMinutes(minutes) {
  if (minutes == null || Number.isNaN(Number(minutes))) return "-";
  const total = Math.max(0, Math.round(Number(minutes)));
  const hours = Math.floor(total / 60);
  const mins = total % 60;
  return `${hours} год ${mins.toString().padStart(2, "0")} хв`;
}

function formatDurationSeconds(seconds) {
  if (seconds == null || Number.isNaN(Number(seconds))) return "-";
  return formatDurationMinutes(Number(seconds) / 60);
}

function formatKm(value) {
  if (value == null || value === "" || Number.isNaN(Number(value))) return "—";
  return `${Number(value).toFixed(1)} км`;
}

function routePreviewStatusText(preview) {
  if (!preview) return "Маршрут ще не побудовано";
  if (preview.fallback) return "Маршрут побудовано за спрощеною геометрією";

  const distance = `${preview.distanceKm.toFixed(1)} км`;
  const duration = preview.durationSeconds != null
    ? `, орієнтовно ${formatDurationSeconds(preview.durationSeconds)}`
    : "";
  return `Маршрут готовий: ${distance}${duration}`;
}

function createMapMarkerElement(kind, options = {}) {
  const element = document.createElement("div");
  element.className = `map-marker map-marker--${kind}${options.className ? ` ${options.className}` : ""}`;
  element.innerHTML = `<span class="map-marker__glyph">${options.html || options.glyph || ""}</span>`;
  if (options.title) element.title = options.title;
  return element;
}

const CRUD_CONFIG = {
  vehicles: {
    endpoint: "/api/vehicles",
    deleteUrl: (id) => `/api/vehicles/${id}`,
    fields: [
      { name: "registration_number", label: "Держ. номер", type: "text", required: true },
      { name: "model", label: "Модель", type: "text", required: true },
      { name: "category", label: "Категорія", type: "select", options: ["cargo", "passenger", "service", "special"], placeholder: "Оберіть категорію" },
      { name: "fuel_type", label: "Тип пального", type: "select", options: ["diesel", "petrol", "electric"], placeholder: "Оберіть тип пального" },
      { name: "battery_capacity_kwh", label: "Батарея, кВт·год", type: "number", step: "0.1" },
      { name: "odometer_km", label: "Пробіг, км", type: "number", step: "0.1" },
      { name: "status", label: "Статус", type: "select", options: ["active", "idle", "maintenance", "offline"], placeholder: "Оберіть статус" },
    ],
    columns: [
      { key: "id", label: "ID" },
      { key: "registration_number", label: "Номер" },
      { key: "model", label: "Модель" },
      { key: "category", label: "Категорія" },
      { key: "fuel_type", label: "Пальне" },
      { key: "status", label: "Статус" },
      { key: "odometer_km", label: "Пробіг", format: formatKm },
    ],
  },
  drivers: {
    endpoint: "/api/drivers",
    deleteUrl: (id) => `/api/drivers/${id}`,
    fields: [
      { name: "full_name", label: "ПІБ", type: "text", required: true },
      { name: "license_number", label: "Номер посвідчення", type: "text", required: true },
      { name: "phone", label: "Телефон", type: "text" },
      { name: "status", label: "Статус", type: "select", options: ["available", "on_trip", "on_break", "delay", "offline"], placeholder: "Оберіть статус" },
      { name: "assigned_vehicle_id", label: "ID транспорту", type: "number" },
    ],
    columns: [
      { key: "id", label: "ID" },
      { key: "full_name", label: "ПІБ" },
      { key: "license_number", label: "Посвідчення" },
      { key: "phone", label: "Телефон" },
      { key: "status", label: "Статус" },
      { key: "assigned_vehicle_id", label: "Транспорт" },
    ],
  },
  users: {
    endpoint: "/api/users",
    deleteUrl: (id) => `/api/users/${id}`,
    fields: [
      { name: "username", label: "Логін", type: "text", required: true },
      { name: "email", label: "Email", type: "email", required: true },
      { name: "password", label: "Пароль", type: "password", requiredOnCreate: true },
      { name: "role", label: "Роль", type: "select", options: ["admin", "dispatcher", "driver"], placeholder: "Оберіть роль" },
      { name: "driver_id", label: "ID водія", type: "number" },
    ],
    columns: [
      { key: "id", label: "ID" },
      { key: "username", label: "Логін" },
      { key: "email", label: "Email" },
      { key: "role", label: "Роль" },
      { key: "driver_id", label: "ID водія" },
      { key: "created_at", label: "Створено", format: formatDateTime },
    ],
  },
  routes: {
    endpoint: "/api/routes",
    deleteUrl: (id) => `/api/routes/${id}`,
    fields: [
      { name: "name", label: "Назва", type: "text", required: true },
      { name: "vehicle_id", label: "ID транспорту", type: "number", required: true },
      { name: "driver_id", label: "ID водія", type: "number" },
      { name: "origin_name", label: "Початкова точка", type: "text", required: true },
      { name: "destination_name", label: "Кінцева точка", type: "text", required: true },
      { name: "start_latitude", label: "Початкова широта", type: "number", step: "0.000001", hidden: true },
      { name: "start_longitude", label: "Початкова довгота", type: "number", step: "0.000001", hidden: true },
      { name: "end_latitude", label: "Кінцева широта", type: "number", step: "0.000001", hidden: true },
      { name: "end_longitude", label: "Кінцева довгота", type: "number", step: "0.000001", hidden: true },
      { name: "planned_distance_km", label: "Дистанція, км", type: "number", step: "0.1", required: true, readonly: true },
      { name: "planned_start_at", label: "Початок", type: "datetime-local" },
      { name: "planned_end_at", label: "Кінець", type: "datetime-local", hidden: true },
      { name: "status", label: "Статус", type: "select", options: ["planned", "in_progress", "completed"], placeholder: "Оберіть статус" },
    ],
    columns: [
      { key: "id", label: "ID" },
      { key: "name", label: "Назва" },
      { key: "origin_name", label: "Звідки" },
      { key: "destination_name", label: "Куди" },
      { key: "vehicle_id", label: "Транспорт" },
      { key: "status", label: "Статус" },
      { key: "planned_distance_km", label: "Км", format: formatKm },
    ],
  },
  maintenance: {
    endpoint: "/api/maintenance",
    deleteUrl: (id) => `/api/maintenance/${id}`,
    fields: [
      { name: "vehicle_id", label: "ID транспорту", type: "number", required: true },
      { name: "service_type", label: "Тип сервісу", type: "text", required: true },
      { name: "due_date", label: "Дата виконання", type: "datetime-local", required: true },
      { name: "status", label: "Статус", type: "select", options: ["scheduled", "overdue", "completed"], placeholder: "Оберіть статус" },
      { name: "notes", label: "Примітки", type: "text" },
      { name: "completed_at", label: "Завершено", type: "datetime-local", hidden: true },
    ],
    columns: [
      { key: "id", label: "ID" },
      { key: "vehicle_id", label: "Транспорт" },
      { key: "service_type", label: "Тип" },
      { key: "due_date", label: "Дата", format: formatDateTime },
      { key: "status", label: "Статус" },
      { key: "completed_at", label: "Завершено", format: formatDateTime },
    ],
  },
  "charging-stations": {
    endpoint: "/api/charging-stations",
    deleteUrl: (id) => `/api/charging-stations/${id}`,
    fields: [
      { name: "name", label: "Назва", type: "text", required: true },
      { name: "latitude", label: "Широта", type: "number", step: "0.000001", required: true },
      { name: "longitude", label: "Довгота", type: "number", step: "0.000001", required: true },
      { name: "connector_type", label: "Конектор", type: "text" },
      { name: "power_kw", label: "Потужність, кВт", type: "number", step: "0.1" },
      { name: "availability_status", label: "Статус", type: "select", options: ["available", "busy", "maintenance"], placeholder: "Оберіть статус" },
    ],
    columns: [
      { key: "id", label: "ID" },
      { key: "name", label: "Назва" },
      { key: "connector_type", label: "Конектор" },
      { key: "power_kw", label: "Потужність" },
      { key: "availability_status", label: "Статус" },
    ],
  },
};

function authHeaders() {
  return state.token ? { Authorization: `Bearer ${state.token}` } : {};
}

async function api(url, options = {}) {
  let response = await fetch(url, {
    headers: {
      "Content-Type": "application/json",
      ...authHeaders(),
      ...(options.headers || {}),
    },
    ...options,
  });

  if ((response.status === 401 || response.status === 422) && state.token) {
    clearSession();
    if (window.APP_CONFIG?.urls?.loginPage) {
      window.location.href = window.APP_CONFIG.urls.loginPage;
    }
    throw new Error("Сесію завершено. Увійдіть у систему ще раз.");
  }

  if (!response.ok) {
    const payload = await response.json().catch(() => ({ error: "Не вдалося виконати запит" }));
    throw new Error(payload.error || "Не вдалося виконати запит");
  }
  return response.json();
}

function saveSession(token, user) {
  state.token = token || "";
  state.user = user || null;
  localStorage.setItem("fleet_token", state.token);
  localStorage.setItem("fleet_user", JSON.stringify(state.user));
  updateUserBadges();
}

function clearSession() {
  saveSession("", null);
}

function defaultLandingUrl() {
  return state.user?.role === "driver"
    ? window.APP_CONFIG.urls.driverDashboard
    : window.APP_CONFIG.urls.dashboard;
}

function updateUserBadges() {
  const name = state.user ? `${state.user.username} (${state.user.role})` : "Гість";
  const authStatus = document.getElementById("auth-status");
  const currentUser = document.getElementById("current-user");
  if (authStatus) authStatus.textContent = name;
  if (currentUser) currentUser.textContent = name;
  document.querySelectorAll(".admin-only-link").forEach((link) => {
    link.style.display = state.user?.role === "admin" ? "" : "none";
  });
}

function showAlert(message, isError = false) {
  const alert = document.getElementById("page-alert");
  if (!alert) return;
  alert.textContent = message || "";
  alert.classList.toggle("error", Boolean(isError));
}

function fieldLabelMarkup(field) {
  const requiredMark = fieldIsRequired(field) && !field.hidden
    ? '<span class="required-mark" aria-hidden="true">*</span><span class="required-text">Обов\'язкове поле</span>'
    : "";
  return `
    <span class="field-label">
      ${field.label}
      ${requiredMark}
    </span>
  `;
}

function fieldErrorId(fieldName) {
  return `field-error-${fieldName}`;
}

function setFieldError(input, message) {
  if (!input) return;
  const field = input.closest(".field");
  const errorNode = field?.querySelector(".field-error");
  if (errorNode) errorNode.textContent = message || "";
  field?.classList.toggle("has-error", Boolean(message));
  input.setAttribute("aria-invalid", message ? "true" : "false");
}

function clearFieldError(input) {
  setFieldError(input, "");
}

function fieldIsRequired(field) {
  if (field.required) return true;
  return Boolean(field.requiredOnCreate && !state.editingId);
}

function validateFieldValue(config, field, rawValue, form) {
  const value = typeof rawValue === "string" ? rawValue.trim() : rawValue;
  if (field.hidden) return "";
  if (fieldIsRequired(field) && (value == null || value === "")) {
    return "Заповніть це поле.";
  }
  if (value == null || value === "") return "";

  if (field.type === "number") {
    const numeric = Number(value);
    if (!Number.isFinite(numeric)) return "Введіть коректне число.";
    if (field.name.endsWith("_id")) {
      if (!Number.isInteger(numeric) || numeric <= 0) return "Вкажіть додатнє ціле число.";
    }
    if (field.name.includes("latitude") && (numeric < -90 || numeric > 90)) {
      return "Широта має бути в межах від -90 до 90.";
    }
    if (field.name.includes("longitude") && (numeric < -180 || numeric > 180)) {
      return "Довгота має бути в межах від -180 до 180.";
    }
    if (["battery_capacity_kwh", "odometer_km", "planned_distance_km", "power_kw"].includes(field.name) && numeric < 0) {
      return "Значення не може бути від'ємним.";
    }
    if (field.name === "planned_distance_km" && window.APP_CONFIG.entityKey === "routes" && numeric <= 0) {
      return "Спочатку побудуйте маршрут, щоб отримати дистанцію.";
    }
  }

  if (field.type === "datetime-local" && Number.isNaN(new Date(value).getTime())) {
    return "Вкажіть коректну дату та час.";
  }

  if (field.name === "registration_number" && !/^[A-Za-zА-Яа-яІіЇїЄє0-9 -]{4,12}$/u.test(value)) {
    return "Номер має містити 4-12 символів без спецзнаків.";
  }
  if (field.name === "full_name" && value.split(/\s+/).filter(Boolean).length < 2) {
    return "Вкажіть щонайменше ім'я та прізвище.";
  }
  if (field.name === "license_number" && value.length < 5) {
    return "Номер посвідчення має містити щонайменше 5 символів.";
  }
  if (field.name === "phone" && !/^\+?[0-9()\-\s]{10,20}$/.test(value)) {
    return "Вкажіть телефон у коректному форматі.";
  }
  if (field.name === "username" && !/^[A-Za-z0-9_.-]{3,30}$/.test(value)) {
    return "Логін має містити 3-30 символів: латиниця, цифри, крапка, дефіс або підкреслення.";
  }
  if (field.name === "email" && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) {
    return "Вкажіть коректний email.";
  }
  if (field.name === "password" && value.length < 6) {
    return "Пароль має містити щонайменше 6 символів.";
  }
  if (["name", "model", "service_type"].includes(field.name) && value.length < 2) {
    return "Поле має містити щонайменше 2 символи.";
  }
  if (["origin_name", "destination_name"].includes(field.name) && value.length < 3) {
    return "Вкажіть повнішу адресу або назву локації.";
  }
  if (config.endpoint === "/api/routes" && field.name === "destination_name") {
    const originValue = form.querySelector('[name="origin_name"]')?.value?.trim().toLowerCase();
    if (originValue && originValue === value.toLowerCase()) {
      return "Початкова і кінцева точки не можуть збігатися.";
    }
  }
  if (config.endpoint === "/api/users" && field.name === "driver_id") {
    const roleValue = form.querySelector('[name="role"]')?.value;
    if (roleValue === "driver" && (!Number.isInteger(Number(value)) || Number(value) <= 0)) {
      return "Для ролі водія потрібно вказати коректний ID водія.";
    }
  }

  return "";
}

function validateField(config, input) {
  if (!input) return true;
  const field = config.fields.find((entry) => entry.name === input.name);
  if (!field) return true;
  const message = validateFieldValue(config, field, input.value, input.form || document.getElementById("entity-form"));
  setFieldError(input, message);
  return !message;
}

function validateForm(config, form) {
  let isValid = true;
  config.fields.forEach((field) => {
    if (field.hidden) return;
    const input = form.querySelector(`[name="${field.name}"]`);
    if (!input) return;
    if (!validateField(config, input)) isValid = false;
  });
  return isValid;
}

function bindFieldValidation(config, form) {
  form.querySelectorAll("input, select, textarea").forEach((input) => {
    input.addEventListener("input", () => validateField(config, input));
    input.addEventListener("blur", () => validateField(config, input));
    input.addEventListener("change", () => validateField(config, input));
  });
}

function applyApiErrorsToForm(config, form, message) {
  if (!message) return false;
  let matched = false;
  const lowerMessage = message.toLowerCase();

  if (lowerMessage.startsWith("missing required route fields:")) {
    const fields = message.split(":")[1]?.split(",").map((item) => item.trim()) || [];
    fields.forEach((fieldName) => {
      const input = form.querySelector(`[name="${fieldName}"]`);
      if (input) {
        setFieldError(input, "Заповніть це поле.");
        matched = true;
      }
    });
  }

  if (lowerMessage.startsWith("location not found:")) {
    const missingLocation = message.split(":").slice(1).join(":").trim().toLowerCase();
    ["origin_name", "destination_name"].forEach((fieldName) => {
      const input = form.querySelector(`[name="${fieldName}"]`);
      if (input?.value?.trim().toLowerCase() === missingLocation) {
        setFieldError(input, "Локацію не знайдено. Уточніть адресу.");
        matched = true;
      }
    });
  }

  if (lowerMessage.startsWith("geocoding service is unavailable")) {
    ["origin_name", "destination_name"].forEach((fieldName) => {
      const input = form.querySelector(`[name="${fieldName}"]`);
      if (input) setFieldError(input, "Сервіс пошуку адрес тимчасово недоступний. Спробуйте пізніше.");
    });
    matched = true;
  }

  if (lowerMessage.startsWith("assigned vehicle not found:")) {
    const input = form.querySelector('[name="assigned_vehicle_id"]');
    if (input) {
      setFieldError(input, "Такого транспорту не існує. Вкажіть ID наявного авто.");
      matched = true;
    }
  }

  if (lowerMessage.includes("referenced record does not exist")) {
    const vehicleInput = form.querySelector('[name="assigned_vehicle_id"]') || form.querySelector('[name="vehicle_id"]');
    if (vehicleInput) {
      setFieldError(vehicleInput, "Пов'язаний запис не знайдено. Перевірте ID.");
      matched = true;
    }
  }

  return matched;
}

function startClock() {
  const clock = document.getElementById("live-clock");
  if (!clock) return;
  const render = () => {
    clock.textContent = new Date().toLocaleTimeString("uk-UA");
  };
  render();
  window.setInterval(render, 1000);
}

function bindLogout() {
  const button = document.getElementById("logout-btn");
  if (!button) return;
  button.addEventListener("click", () => {
    clearSession();
    window.location.href = window.APP_CONFIG.urls.loginPage;
  });
}

function requireAuth() {
  const isAuthPage = document.body.dataset.authPage === "1";
  if (!isAuthPage && !state.token) {
    window.location.href = window.APP_CONFIG.urls.loginPage;
    return false;
  }
  if (!isAuthPage && window.APP_CONFIG.entityKey === "users" && state.user?.role !== "admin") {
    window.location.href = window.APP_CONFIG.urls.dashboard;
    return false;
  }
  if (!isAuthPage && state.user?.role === "driver" && window.APP_CONFIG.pageKey !== "driver") {
    window.location.href = window.APP_CONFIG.urls.driverDashboard;
    return false;
  }
  if (!isAuthPage && state.user?.role && state.user.role !== "driver" && window.APP_CONFIG.pageKey === "driver") {
    window.location.href = window.APP_CONFIG.urls.dashboard;
    return false;
  }
  return true;
}
