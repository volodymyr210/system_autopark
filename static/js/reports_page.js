const reportsState = {
  payload: null,
  charts: {},
};

const REPORT_CONFIG = {
  vehicles: {
    title: "Звіт по транспортних засобах",
    tableId: "vehicles-report-table",
    countId: "vehicles-report-count",
    searchPlaceholder: "Пошук у звіті по транспорту",
    columns: [
      { key: "vehicle_id", label: "ID авто" },
      { key: "brand_model", label: "Марка / модель" },
      { key: "registration_number", label: "Номерний знак" },
      { key: "total_odometer_km", label: "Загальний пробіг, км", type: "number" },
      { key: "trip_count", label: "Кількість поїздок" },
      { key: "total_drive_hours", label: "Час у дорозі", type: "duration" },
      { key: "max_speed_kmh", label: "Максимальна швидкість", type: "number" },
      { key: "fuel_usage_display", label: "Витрати палива / енергії" },
      { key: "status", label: "Статус" },
    ],
  },
  trips: {
    title: "Звіт по поїздках",
    tableId: "trips-report-table",
    countId: "trips-report-count",
    searchPlaceholder: "Пошук у звіті по маршрутах",
    columns: [
      { key: "route_id", label: "ID маршруту" },
      { key: "vehicle", label: "Авто" },
      { key: "driver", label: "Водій" },
      { key: "origin", label: "Початкова точка" },
      { key: "destination", label: "Кінцева точка" },
      { key: "started_at", label: "Час початку", type: "datetime" },
      { key: "finished_at", label: "Час завершення", type: "datetime" },
      { key: "duration_hours", label: "Тривалість", type: "duration" },
      { key: "distance_km", label: "Відстань, км", type: "number" },
      { key: "average_speed_kmh", label: "Середня швидкість", type: "number" },
    ],
  },
  drivers: {
    title: "Звіт по водіях",
    tableId: "drivers-report-table",
    countId: "drivers-report-count",
    searchPlaceholder: "Пошук у звіті по водіях",
    columns: [
      { key: "full_name", label: "ПІБ" },
      { key: "trip_count", label: "Кількість поїздок" },
      { key: "total_distance_km", label: "Загальний пробіг, км", type: "number" },
      { key: "average_speed_kmh", label: "Середня швидкість", type: "number" },
      { key: "speeding_violations", label: "Порушення швидкості" },
      { key: "harsh_braking_count", label: "Різкі гальмування" },
      { key: "rating_score", label: "Рейтинг, /100", type: "number" },
    ],
  },
  fuel: {
    title: "Звіт по паливу",
    tableId: "fuel-report-table",
    countId: "fuel-report-count",
    searchPlaceholder: "Пошук у звіті по паливу",
    columns: [
      { key: "vehicle", label: "Авто" },
      { key: "period_distance_km", label: "Пробіг за період, км", type: "number" },
      { key: "fuel_used_display", label: "Витрати" },
      { key: "period_fuel_display", label: "Витрати за період" },
      { key: "avg_per_100km", label: "Середня на 100 км", type: "number" },
      { key: "estimated_range_km", label: "Запас ходу, км", type: "number" },
    ],
  },
  maintenance: {
    title: "Звіт по техобслуговуванню",
    tableId: "maintenance-report-table",
    countId: "maintenance-report-count",
    searchPlaceholder: "Пошук у звіті по ТО",
    columns: [
      { key: "vehicle", label: "Авто" },
      { key: "last_service_at", label: "Останнє ТО", type: "datetime" },
      { key: "next_service_at", label: "Наступне ТО", type: "datetime" },
      { key: "service_type", label: "Тип робіт" },
      { key: "cost_estimate", label: "Витрати, грн", type: "number" },
      { key: "status", label: "Статус" },
    ],
  },
  gps: {
    title: "GPS-лог переміщень",
    tableId: "gps-report-table",
    countId: "gps-report-count",
    searchPlaceholder: "Пошук у GPS-лозі",
    columns: [
      { key: "vehicle", label: "Авто" },
      { key: "timestamp", label: "Час", type: "datetime" },
      { key: "latitude", label: "Широта", type: "number" },
      { key: "longitude", label: "Довгота", type: "number" },
      { key: "speed_kmh", label: "Швидкість", type: "number" },
    ],
  },
};

function reportsAuthHeaders() {
  const token = localStorage.getItem("fleet_token") || "";
  return token ? { Authorization: `Bearer ${token}` } : {};
}

function clearReportsSession() {
  localStorage.removeItem("fleet_token");
  localStorage.removeItem("fleet_user");
}

function redirectReportsToLogin() {
  const loginPage = window.APP_CONFIG?.urls?.loginPage || "/login";
  window.location.href = loginPage;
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

async function fetchAnalytics(period) {
  let response = await fetch(`/api/reports/analytics?period=${encodeURIComponent(period)}`, {
    headers: {
      "Content-Type": "application/json",
      ...reportsAuthHeaders(),
    },
  });

  if ((response.status === 401 || response.status === 422) && localStorage.getItem("fleet_token")) {
    clearReportsSession();
    redirectReportsToLogin();
    throw new Error("Сесію завершено. Увійдіть у систему ще раз.");
  }

  if (!response.ok) {
    const payload = await response.json().catch(() => ({ error: "Не вдалося завантажити аналітику." }));
    throw new Error(payload.error || "Не вдалося завантажити аналітику.");
  }

  return response.json();
}

function formatReportDateTime(value) {
  if (!value) return "—";
  return new Date(value).toLocaleString("uk-UA");
}

function formatReportNumber(value) {
  if (value == null || value === "") return "—";
  return Number(value).toLocaleString("uk-UA", {
    maximumFractionDigits: 2,
  });
}

function formatReportDuration(hoursValue) {
  if (hoursValue == null || hoursValue === "") return "—";
  const totalMinutes = Math.max(0, Math.round(Number(hoursValue) * 60));
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  return `${hours} год ${minutes.toString().padStart(2, "0")} хв`;
}

function reportCellValue(column, item) {
  const value = item[column.key];
  if (column.type === "datetime") return formatReportDateTime(value);
  if (column.type === "duration") return formatReportDuration(value);
  if (column.type === "number") return formatReportNumber(value);
  if (column.key === "status") {
    if (item.registration_number || item.brand_model) return localizeEnum("vehicle_status", value);
    if (item.route_id) return localizeEnum("route_status", value);
  }
  return value ?? "—";
}

function reportCellMarkup(reportKey, column, item) {
  if (reportKey === "maintenance" && column.key === "status") {
    const status = maintenanceStatusInfo(item.status);
    return `<span class="status-pill ${status.className}">${status.label}</span>`;
  }
  return reportCellValue(column, item);
}

function renderSummary(summary) {
  const target = document.getElementById("reports-summary");
  if (!target) return;

  const cards = [
    ["Транспорт", summary.vehicle_count],
    ["Поїздки", summary.trip_count],
    ["Пробіг, км", summary.distance_km],
    ["Порушення", summary.speeding_violations],
    ["ТО до уваги", summary.maintenance_due_count],
  ];

  target.innerHTML = cards
    .map(
      ([label, value]) => `
        <article class="metric-card">
          <span>${label}</span>
          <strong>${value}</strong>
        </article>
      `,
    )
    .join("");
}

function destroyChart(key) {
  if (reportsState.charts[key]) {
    reportsState.charts[key].destroy();
  }
}

function renderBarChart(key, canvasId, label, items, color) {
  if (!window.Chart) return;
  const canvas = document.getElementById(canvasId);
  if (!canvas) return;

  destroyChart(key);
  reportsState.charts[key] = new window.Chart(canvas, {
    type: "bar",
    data: {
      labels: items.map((item) => item.label),
      datasets: [
        {
          label,
          data: items.map((item) => item.value),
          backgroundColor: color,
          borderRadius: 10,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: {
          display: false,
        },
      },
      scales: {
        y: {
          beginAtZero: true,
          suggestedMax: key === "drivers" ? 100 : undefined,
          max: key === "drivers" ? 100 : undefined,
        },
      },
    },
  });
}

function renderCharts(charts) {
  renderBarChart("mileage", "mileage-chart", "Пробіг, км", charts.mileage_by_vehicle || [], "rgba(13, 124, 109, 0.8)");
  renderBarChart("speed", "speed-chart", "Максимальна швидкість", charts.max_speed_by_vehicle || [], "rgba(18, 102, 176, 0.8)");
  renderBarChart("drivers", "drivers-chart", "Рейтинг /100", charts.driver_ranking || [], "rgba(194, 138, 31, 0.8)");
}

function showReportsAlert(message, isError = false) {
  const alert = document.getElementById("reports-alert");
  if (!alert) return;
  alert.textContent = message || "";
  alert.classList.toggle("error", Boolean(isError));
}

function currentPeriodLabel(period) {
  const labels = {
    day: "Період: за день",
    week: "Період: за тиждень",
    month: "Період: за місяць",
  };
  return labels[period] || labels.week;
}

function updateMeta(meta) {
  const periodLabel = document.getElementById("reports-period-label");
  const generatedAt = document.getElementById("reports-generated-at");
  if (periodLabel) periodLabel.textContent = currentPeriodLabel(meta.period);
  if (generatedAt) generatedAt.textContent = `Оновлення: ${formatReportDateTime(meta.generated_at)}`;
}

function ensureReportSearchControls() {
  Object.entries(REPORT_CONFIG).forEach(([reportKey, config]) => {
    const count = document.getElementById(config.countId);
    const title = count?.closest(".section-title");
    if (!count || !title || title.querySelector(`[data-report-search="${reportKey}"]`)) return;

    const tools = document.createElement("div");
    tools.className = "report-table-toolbar";

    const input = document.createElement("input");
    input.type = "search";
    input.className = "widget-search";
    input.placeholder = config.searchPlaceholder;
    input.dataset.reportSearch = reportKey;
    input.id = `report-search-${reportKey}`;

    tools.append(input, count);
    title.append(tools);
  });
}

function filteredReportRows(reportKey, rows) {
  const searchTerm = document.getElementById(`report-search-${reportKey}`)?.value || "";
  return rows.filter((row) =>
    matchesSearchTerm(
      REPORT_CONFIG[reportKey].columns.map((column) => reportCellValue(column, row)),
      searchTerm,
    ),
  );
}

function renderReportTable(reportKey, rows) {
  const config = REPORT_CONFIG[reportKey];
  const table = document.getElementById(config.tableId);
  const count = document.getElementById(config.countId);
  if (!table || !count) return;

  const visibleRows = filteredReportRows(reportKey, rows);
  const head = `
    <thead>
      <tr>${config.columns.map((column) => `<th>${column.label}</th>`).join("")}</tr>
    </thead>
  `;
  const body = visibleRows.length
    ? `
      <tbody>
        ${visibleRows.map((row) => `
          <tr>${config.columns.map((column) => `<td>${reportCellMarkup(reportKey, column, row)}</td>`).join("")}</tr>
        `).join("")}
      </tbody>
    `
    : `
      <tbody>
        <tr><td colspan="${config.columns.length}">${rows.length ? "За вашим запитом дані не знайдено." : "За обраний період дані відсутні."}</td></tr>
      </tbody>
    `;

  table.innerHTML = head + body;
  count.textContent = visibleRows.length === rows.length ? String(rows.length) : `${visibleRows.length}/${rows.length}`;
}

function renderAnalytics(payload) {
  reportsState.payload = payload;
  updateMeta(payload.meta);
  renderSummary(payload.summary);
  renderCharts(payload.charts);

  Object.keys(REPORT_CONFIG).forEach((reportKey) => {
    renderReportTable(reportKey, payload[reportKey] || []);
  });
}

async function refreshReports() {
  const period = document.getElementById("reports-period")?.value || "week";
  showReportsAlert("Завантаження аналітики...");
  const payload = await fetchAnalytics(period);
  renderAnalytics(payload);
  showReportsAlert("Аналітику оновлено.");
}

function exportRowsFor(reportKey) {
  const config = REPORT_CONFIG[reportKey];
  const rows = filteredReportRows(reportKey, reportsState.payload?.[reportKey] || []);
  return rows.map((row) =>
    config.columns.reduce((accumulator, column) => {
      accumulator[column.label] = reportCellValue(column, row);
      return accumulator;
    }, {}),
  );
}

function exportToExcel() {
  if (!window.XLSX) {
    showReportsAlert("Бібліотека Excel не завантажилась.", true);
    return;
  }

  const reportKey = document.getElementById("export-report")?.value || "vehicles";
  const config = REPORT_CONFIG[reportKey];
  const rows = exportRowsFor(reportKey);
  const workbook = window.XLSX.utils.book_new();
  const worksheet = window.XLSX.utils.json_to_sheet(rows);
  window.XLSX.utils.book_append_sheet(workbook, worksheet, config.title.slice(0, 30));
  const period = reportsState.payload?.meta?.period || "week";
  window.XLSX.writeFile(workbook, `${reportKey}-${period}.xlsx`);
}

function exportToPdf() {
  const reportKey = document.getElementById("export-report")?.value || "vehicles";
  const config = REPORT_CONFIG[reportKey];
  const rows = filteredReportRows(reportKey, reportsState.payload?.[reportKey] || []);
  const period = reportsState.payload?.meta?.period || "week";
  const printWindow = window.open("", "_blank", "width=1200,height=900");

  if (!printWindow) {
    showReportsAlert("Дозвольте відкриття нового вікна для експорту PDF.", true);
    return;
  }

  const tableHead = config.columns.map((column) => `<th>${column.label}</th>`).join("");
  const tableBody = rows.length
    ? rows
      .map(
        (row) => `
          <tr>
            ${config.columns.map((column) => `<td>${reportCellValue(column, row)}</td>`).join("")}
          </tr>
        `,
      )
      .join("")
    : `<tr><td colspan="${config.columns.length}">За обраний період дані відсутні.</td></tr>`;

  printWindow.document.write(`
    <!DOCTYPE html>
    <html lang="uk">
      <head>
        <meta charset="UTF-8" />
        <title>${config.title}</title>
        <style>
          body { font-family: "Segoe UI", Arial, sans-serif; padding: 24px; color: #18232f; }
          h1 { margin: 0 0 8px; font-size: 24px; }
          p { margin: 0 0 18px; color: #62707d; }
          table { width: 100%; border-collapse: collapse; font-size: 12px; }
          th, td { border: 1px solid #d9e2e8; padding: 8px; text-align: left; vertical-align: top; }
          th { background: #edf3f6; }
        </style>
      </head>
      <body>
        <h1>${config.title}</h1>
        <p>${currentPeriodLabel(period)}</p>
        <table>
          <thead>
            <tr>${tableHead}</tr>
          </thead>
          <tbody>${tableBody}</tbody>
        </table>
      </body>
    </html>
  `);
  printWindow.document.close();
  printWindow.focus();
  printWindow.print();
}

function bindReportsControls() {
  document.getElementById("reports-refresh")?.addEventListener("click", async () => {
    try {
      await refreshReports();
    } catch (error) {
      showReportsAlert(error.message, true);
    }
  });

  document.getElementById("reports-period")?.addEventListener("change", async () => {
    try {
      await refreshReports();
    } catch (error) {
      showReportsAlert(error.message, true);
    }
  });

  document.querySelectorAll("[data-report-search]").forEach((input) => {
    input.addEventListener("input", () => {
      if (!reportsState.payload) return;
      Object.keys(REPORT_CONFIG).forEach((reportKey) => {
        renderReportTable(reportKey, reportsState.payload[reportKey] || []);
      });
    });
  });

  document.getElementById("export-excel")?.addEventListener("click", exportToExcel);
  document.getElementById("export-pdf")?.addEventListener("click", exportToPdf);
}

window.addEventListener("load", async () => {
  if (document.body.dataset.page !== "reports") return;
  ensureReportSearchControls();
  bindReportsControls();
  try {
    await refreshReports();
  } catch (error) {
    showReportsAlert(error.message, true);
  }
});
