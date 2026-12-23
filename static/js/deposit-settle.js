/* Quyết toán tiền cọc: thêm/xóa khoản khấu trừ và tính tóm tắt giống hệt phía máy chủ. */
(function () {
  const form = document.getElementById("dep-settle-form");
  if (!form) return;
  const rows = document.getElementById("dep-rows");
  const tpl = document.getElementById("dep-row-tpl");
  const held = Number(form.dataset.held || 0);
  const fmt = (n) => Math.round(n).toLocaleString("vi-VN") + " đ";
  const parse = (v) => Number(String(v || "").replace(/[^\d]/g, "")) || 0;
  const out = (key, value) => { const el = form.querySelector(`[data-sum="${key}"]`); if (el) el.textContent = value; };
  const show = (key, on) => { const el = form.querySelector(`[data-sum-row="${key}"]`); if (el) el.hidden = !on; };

  function addRow(kind, label) {
    const row = tpl.content.firstElementChild.cloneNode(true);
    if (kind) row.querySelector("select").value = kind;
    if (label) row.querySelector("[name=deduction_description]").value = label;
    rows.appendChild(row);
    row.querySelector(label ? "[name=deduction_amount]" : "[name=deduction_description]").focus();
    update();
  }

  function update() {
    let remaining = held, debt = 0, uncovered = 0, other = 0;
    form.querySelectorAll("input[name=invoices]").forEach((box) => {
      if (!box.checked) return;
      const balance = Number(box.dataset.balance || 0);
      const offset = Math.max(Math.min(balance, remaining), 0);
      debt += offset; remaining -= offset; uncovered += balance - offset;
    });
    rows.querySelectorAll("[name=deduction_amount]").forEach((input) => {
      const amount = parse(input.value);
      other += amount; remaining -= amount;
    });
    const forfeit = form.querySelector("input[name=mode]:checked")?.value === "forfeit";
    const penalty = forfeit && remaining > 0 ? remaining : 0;
    if (penalty) remaining = 0;
    const refund = Math.max(remaining, 0);
    const shortfall = remaining < 0 ? -remaining : 0;
    out("debt", debt ? "-" + fmt(debt) : fmt(0));
    out("other", other ? "-" + fmt(other) : fmt(0));
    out("penalty", "-" + fmt(penalty));
    out("refund", fmt(refund));
    out("short", fmt(shortfall));
    out("uncovered", fmt(uncovered));
    show("penalty", penalty > 0);
    show("short", shortfall > 0);
    show("uncovered", uncovered > 0);
    form.querySelectorAll("[data-refund-field]").forEach((el) => { el.hidden = refund <= 0; });
    form.querySelectorAll(".dep-mode").forEach((label) => {
      label.classList.toggle("is-active", label.querySelector("input").checked);
    });
  }

  form.addEventListener("input", update);
  form.addEventListener("change", update);
  document.getElementById("dep-add").addEventListener("click", () => addRow());
  form.querySelectorAll(".dep-chip").forEach((chip) => chip.addEventListener("click", () => addRow(chip.dataset.kind, chip.dataset.label)));
  rows.addEventListener("click", (e) => {
    const x = e.target.closest(".dep-row-x");
    if (!x) return;
    x.closest(".dep-row").remove();
    update();
  });
  // Số tiền: chỉ giữ chữ số, hiển thị phân cách nghìn.
  rows.addEventListener("input", (e) => {
    if (e.target.name !== "deduction_amount") return;
    const digits = e.target.value.replace(/[^\d]/g, "");
    e.target.value = digits ? Number(digits).toLocaleString("vi-VN") : "";
  });
  update();
})();
