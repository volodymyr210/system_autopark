function bindLogin() {
  const form = document.getElementById("login-form");
  if (!form) return;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      const payload = Object.fromEntries(new FormData(form).entries());
      payload.username = (payload.username || "").trim();
      payload.password = (payload.password || "").trim();
      const data = await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      saveSession(data.access_token, data.user);
      showAlert("Вхід успішний. Переадресація...");
      window.setTimeout(() => {
        window.location.href = data.user?.role === "driver"
          ? window.APP_CONFIG.urls.driverDashboard
          : defaultLandingUrl();
      }, 400);
    } catch (error) {
      showAlert(error.message, true);
    }
  });
}
