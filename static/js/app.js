(() => {
  // 1. Accessible password visibility toggles without inline JS
  document.querySelectorAll("[data-toggle-password]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetId = btn.getAttribute("data-toggle-password");
      const input = document.getElementById(targetId);
      if (!input) return;
      const isHidden = input.type === "password";
      input.type = isHidden ? "text" : "password";
      btn.setAttribute("aria-pressed", String(isHidden));
      btn.setAttribute("aria-label", isHidden ? "Hide password" : "Show password");
      const labelSpan = btn.querySelector("[data-toggle-label]");
      if (labelSpan) {
        labelSpan.textContent = isHidden ? "Hide" : "Show";
      }
    });
  });

  // 2. Sync ARIA invalid state on interaction without premature page-load errors
  const touched = new WeakSet();
  const syncControlAria = (el) => {
    if (!el.matches || !el.matches("input, select, textarea")) return;
    const isInvalid = el.matches(":user-invalid");
    if (isInvalid) {
      el.classList.add("user-invalid-fallback");
      el.setAttribute("aria-invalid", "true");
    } else if (touched.has(el) || el.getAttribute("aria-invalid") !== "true") {
      el.classList.remove("user-invalid-fallback");
      el.setAttribute("aria-invalid", "false");
    }
  };

  document.addEventListener(
    "blur",
    (e) => {
      if (e.target.matches?.("input, select, textarea")) {
        touched.add(e.target);
        syncControlAria(e.target);
      }
    },
    true
  );

  document.addEventListener("input", (e) => {
    if (touched.has(e.target) || e.target.getAttribute?.("aria-invalid") === "true") {
      syncControlAria(e.target);
    }
  });

  document.addEventListener(
    "invalid",
    (e) => {
      touched.add(e.target);
      syncControlAria(e.target);
    },
    true
  );

  // 3. Double-submit guard on valid POST forms
  document.querySelectorAll('form[method="post"], form[method="POST"]').forEach((form) => {
    form.addEventListener("submit", (e) => {
      if (!form.checkValidity()) {
        const firstInvalid = form.querySelector(":invalid");
        if (firstInvalid) firstInvalid.focus();
        return;
      }
      const submitBtn = form.querySelector('button[type="submit"]:not([data-allow-multi])');
      if (submitBtn && !submitBtn.disabled) {
        submitBtn.disabled = true;
      }
    });
  });

  // 4. Dynamic role section toggling in Hostel Admin user form
  const roleSelect = document.getElementById("id_role");
  const studentSection = document.getElementById("student-profile-section");
  const wardenSection = document.getElementById("warden-profile-section");
  if (roleSelect && (studentSection || wardenSection)) {
    const syncRoleSections = () => {
      const role = roleSelect.value;
      if (studentSection) {
        studentSection.hidden = role !== "STUDENT";
      }
      if (wardenSection) {
        wardenSection.hidden = role !== "WARDEN";
      }
    };
    roleSelect.addEventListener("change", syncRoleSections);
    syncRoleSections();
  }
})();
