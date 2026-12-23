document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("viewing-form");
  if (!form) return;
  const result = document.getElementById("viewing-result");
  const submit = document.getElementById("viewing-submit");
  const slot = document.getElementById("viewing-slot");
  const timeBox = document.getElementById("viewing-time");
  const timeSelect = timeBox?.querySelector("select");
  const syncTime = () => {
    if (!slot || !timeBox) return;
    const custom = slot.value === "custom";
    timeBox.hidden = !custom;
    timeSelect.disabled = !custom;
    timeSelect.required = custom;
    if (!custom) timeSelect.value = "";
  };
  slot?.addEventListener("change", () => { syncTime(); if (slot.value === "custom") timeSelect.focus(); });
  syncTime();
  const show = (text, ok) => {
    result.hidden = false;
    result.textContent = text;
    result.classList.toggle("error", !ok);
  };
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const missing = [...form.querySelectorAll("[required]")].find(field => !field.value.trim());
    if (missing) {
      const label = missing.closest("label")?.querySelector("span")?.textContent.replace("*", "").trim().toLowerCase() || "thông tin";
      show(`Vui lòng nhập ${label}.`, false);
      missing.focus();
      return;
    }
    submit.disabled = true;
    try {
      const response = await fetch(form.action, {
        method: "POST", body: new FormData(form), credentials: "same-origin",
        headers: { "X-Requested-With": "fetch" },
      });
      const data = await response.json().catch(() => null);
      if (!data) throw new Error();
      show(data.message, data.ok);
      if (data.ok) {
        form.querySelectorAll("input:not([type=hidden]), textarea").forEach(field => { field.value = ""; });
        if (slot) { slot.value = "morning"; syncTime(); }
      }
    } catch {
      show("Không gửi được yêu cầu. Vui lòng kiểm tra mạng hoặc gọi 0902966704.", false);
    } finally {
      submit.disabled = false;
    }
  });
});
