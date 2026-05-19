window.addEventListener("load", async () => {
  startClock();
  updateUserBadges();
  bindLogout();
  if (!requireAuth()) return;

  const page = window.APP_CONFIG.pageKey;
  if (page === "login") {
    bindLogin();
    return;
  }
  if (page === "dashboard") {
    await initDashboard();
    return;
  }
  if (page === "management") {
    await initCrudPage();
  }
});
