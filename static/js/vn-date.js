/* Ô ngày tháng kiểu Việt Nam: gõ dd/mm/yyyy (tự thêm dấu /) hoặc bấm biểu tượng lịch để chọn. */
(function () {
  const pad = (n) => String(n).padStart(2, "0");
  const MASKS = { date: [2, 4], month: [2], datetime: [2, 4] };
  const MAXLEN = { date: 8, month: 6, datetime: 12 };
  const NATIVE = { date: "date", month: "month", datetime: "datetime-local" };

  function parse(value) {
    const v = (value || "").trim();
    let m = /^(\d{1,2})\/(\d{1,2})\/(\d{4})(?:\s+(\d{1,2}):(\d{2}))?$/.exec(v);
    if (m) return new Date(+m[3], +m[2] - 1, +m[1], +(m[4] || 0), +(m[5] || 0));
    m = /^(\d{1,2})\/(\d{4})$/.exec(v);
    if (m) return new Date(+m[2], +m[1] - 1, 1);
    m = /^(\d{4})-(\d{2})(?:-(\d{2}))?(?:[T ](\d{2}):(\d{2}))?/.exec(v);
    if (m) return new Date(+m[1], +m[2] - 1, +(m[3] || 1), +(m[4] || 0), +(m[5] || 0));
    return null;
  }
  function format(d, kind) {
    if (!d || isNaN(d)) return "";
    if (kind === "month") return pad(d.getMonth() + 1) + "/" + d.getFullYear();
    const day = pad(d.getDate()) + "/" + pad(d.getMonth() + 1) + "/" + d.getFullYear();
    return kind === "datetime" ? day + " " + pad(d.getHours()) + ":" + pad(d.getMinutes()) : day;
  }
  function toISO(value, kind) {
    const d = parse(value);
    if (!d) return "";
    const day = d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate());
    if (kind === "month") return day.slice(0, 7);
    if (kind === "datetime") return day + "T" + pad(d.getHours()) + ":" + pad(d.getMinutes());
    return day;
  }
  window.vnDate = { parse, format, toISO };

  function mask(input, kind) {
    const digits = input.value.replace(/\D/g, "").slice(0, MAXLEN[kind]);
    let out = "";
    for (let i = 0; i < digits.length; i++) {
      if (MASKS[kind].includes(i)) out += "/";
      if (kind === "datetime" && i === 8) out += " ";
      if (kind === "datetime" && i === 10) out += ":";
      out += digits[i];
    }
    input.value = out;
  }

  const ICON = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" x2="16" y1="2" y2="6"/><line x1="8" x2="8" y1="2" y2="6"/><line x1="3" x2="21" y1="10" y2="10"/></svg>';

  function enhance(input) {
    if (input.dataset.vnReady) return;
    input.dataset.vnReady = "1";
    const kind = input.dataset.vnDate || "date";
    input.addEventListener("input", (e) => {
      if (e.inputType && e.inputType.startsWith("delete")) return;
      if (!e.isTrusted) return;
      const atEnd = input.selectionStart === input.value.length;
      mask(input, kind);
      if (atEnd) input.setSelectionRange(input.value.length, input.value.length);
    });

    const wrap = document.createElement("span");
    wrap.className = "vn-date-wrap";
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);
    const native = document.createElement("input");
    native.type = NATIVE[kind];
    native.className = "vn-date-native";
    native.tabIndex = -1;
    native.setAttribute("aria-hidden", "true");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "vn-date-btn";
    btn.title = "Chọn trên lịch";
    btn.setAttribute("aria-label", "Chọn trên lịch");
    btn.innerHTML = ICON;
    wrap.append(native, btn);
    btn.disabled = input.disabled || input.readOnly;
    btn.addEventListener("click", () => {
      native.value = toISO(input.value, kind);
      try { native.showPicker(); } catch (err) { native.focus(); native.click(); }
    });
    native.addEventListener("change", () => {
      if (!native.value) return;
      input.value = format(parse(native.value), kind);
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
    });
  }

  function init(root) {
    (root || document).querySelectorAll("input[data-vn-date]").forEach(enhance);
  }
  window.vnDate.init = init;
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => init());
  else init();
})();
