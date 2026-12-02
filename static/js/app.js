(() => {
  // Password visibility toggle buttons
  document.querySelectorAll("[data-toggle-password]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const input = document.getElementById(btn.getAttribute("data-toggle-password"));
      if (!input) return;
      const hidden = input.type === "password";
      input.type = hidden ? "text" : "password";
      btn.setAttribute("aria-pressed", String(hidden));
      const label = btn.querySelector("[data-toggle-label]");
      if (label) label.textContent = hidden ? "Hide" : "Show";
    });
  });

  // Toggle Student profile fields inside Admin user form
  const roleSelect = document.getElementById("id_role");
  const studentSection = document.getElementById("student-profile-section");
  if (roleSelect && studentSection) {
    const syncSection = () => {
      studentSection.hidden = roleSelect.value !== "STUDENT";
    };
    roleSelect.addEventListener("change", syncSection);
    syncSection();
  }

  // Append selected preset values into comma-separated cycle inputs
  document.querySelectorAll("[data-append-target]").forEach((select) => {
    select.addEventListener("change", () => {
      const val = select.value.trim();
      const target = document.getElementById(select.getAttribute("data-append-target"));
      if (!val || !target) return;
      const existing = target.value
        .split(",")
        .map((item) => item.trim())
        .filter(Boolean);
      const lower = existing.map((item) => item.toLowerCase());
      if (!lower.includes(val.toLowerCase())) {
        existing.push(val);
        target.value = existing.join(", ");
      }
      select.value = "";
    });
  });
})();
