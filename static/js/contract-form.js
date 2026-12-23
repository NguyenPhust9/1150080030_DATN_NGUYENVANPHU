(function () {
  const form = document.getElementById("contract-form");
  if (!form) return;

  const $ = (id) => document.getElementById(id);
  const readJSON = (id) => { try { return JSON.parse($(id).textContent) || []; } catch (e) { return []; } };
  const catalog = readJSON("service-catalog");
  const posted = readJSON("posted-services");
  const isPosted = form.dataset.posted === "1";
  const isEditing = form.dataset.editing === "1";
  const acName = form.dataset.acName;
  const fmt = (n) => Number(n || 0).toLocaleString("vi-VN");

  /* ---------- Phòng: tìm kiếm + tự điền giá ---------- */
  const room = $("id_room");
  const roomSearch = $("room-search");
  const rent = $("id_monthly_rent");
  const deposit = $("id_deposit_amount");
  const roomInfo = $("room-info");
  const allRoomOptions = Array.from(room.options).slice(1).map((o) => o.cloneNode(true));

  roomSearch.addEventListener("input", () => {
    const q = roomSearch.value.trim().toLowerCase();
    const current = room.value;
    while (room.options.length > 1) room.remove(1);
    allRoomOptions
      .filter((o) => !q || o.textContent.toLowerCase().includes(q) || o.value === current)
      .forEach((o) => { const c = o.cloneNode(true); c.selected = o.value === current; room.add(c); });
  });

  const selectedRoom = () => room.options[room.selectedIndex];
  function showRoomInfo() {
    const opt = selectedRoom();
    if (!opt || !opt.value) { roomInfo.textContent = ""; return; }
    const parts = ["Giá niêm yết " + fmt(opt.dataset.rent) + " đ"];
    if (opt.dataset.ac === "1") parts.push("có máy lạnh");
    if (opt.dataset.status === "occupied") parts.push("đang có người thuê");
    roomInfo.textContent = parts.join(" • ");
  }
  room.addEventListener("change", () => {
    const opt = selectedRoom();
    if (opt && opt.value) {
      rent.value = opt.dataset.rent;
      deposit.value = opt.dataset.deposit;
      rent.dispatchEvent(new Event("input"));
      deposit.dispatchEvent(new Event("input"));
      if (opt.dataset.ac === "1") ensureAcRow();
    }
    showRoomInfo();
    Object.values(meterInputs).forEach((i) => { i.dataset.auto = "1"; }); // phòng khác thì lấy lại chỉ số
    loadInitialMeters();
  });

  /* ---------- Khách thuê + người đại diện ---------- */
  const rep = $("id_representative");
  const tenantSearch = $("tenant-search");
  const tenantCount = $("tenant-count");
  const repHint = $("rep-hint");
  const tenantLabels = Array.from(document.querySelectorAll("#tenant-list .cf-tenant"));
  const repOptions = Array.from(rep.options).filter((o) => o.value).map((o) => o.cloneNode(true));

  function syncTenants() {
    const checked = tenantLabels.filter((l) => l.querySelector("input").checked);
    tenantLabels.forEach((l) => l.classList.toggle("is-checked", l.querySelector("input").checked));
    const ids = checked.map((l) => l.querySelector("input").value);
    tenantCount.textContent = "Đã chọn " + ids.length + " khách thuê";
    const current = rep.value;
    while (rep.options.length) rep.remove(0);
    rep.add(new Option(ids.length ? "Chọn người đại diện" : "Chọn khách thuê trước", ""));
    repOptions.filter((o) => ids.includes(o.value)).forEach((o) => rep.add(o.cloneNode(true)));
    rep.disabled = ids.length === 0;
    if (ids.includes(current)) rep.value = current;
    else if (ids.length === 1) rep.value = ids[0];
    repHint.textContent = ids.length ? "Người ký hợp đồng, chọn trong số khách đã tick" : "Chọn khách thuê bên dưới trước";
  }
  // Người đại diện đã chọn trước (khi sửa / form báo lỗi) luôn nằm trong danh sách khách thuê.
  if (rep.value) {
    const box = tenantLabels.map((l) => l.querySelector("input")).find((i) => i.value === rep.value);
    if (box) box.checked = true;
  }
  tenantLabels.forEach((l) => l.querySelector("input").addEventListener("change", syncTenants));
  tenantSearch.addEventListener("input", () => {
    const q = tenantSearch.value.trim().toLowerCase();
    tenantLabels.forEach((l) => { l.hidden = q && !l.textContent.toLowerCase().includes(q); });
  });
  syncTenants();

  /* ---------- Ngày dd/mm/yyyy + nút thời hạn nhanh ---------- */
  const start = $("id_start_date");
  const end = $("id_end_date");
  const pad = (n) => String(n).padStart(2, "0");
  const toVN = (d) => pad(d.getDate()) + "/" + pad(d.getMonth() + 1) + "/" + d.getFullYear();
  function parseVN(value) {
    const m = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec((value || "").trim());
    if (m) return new Date(+m[3], +m[2] - 1, +m[1]);
    const iso = /^(\d{4})-(\d{2})-(\d{2})$/.exec((value || "").trim());
    return iso ? new Date(+iso[1], +iso[2] - 1, +iso[3]) : null;
  }
  [start, end].forEach((input) => {
    input.addEventListener("input", (e) => {
      if (e.inputType && e.inputType.startsWith("delete")) return;
      let digits = input.value.replace(/\D/g, "").slice(0, 8);
      if (digits.length > 4) digits = digits.slice(0, 2) + "/" + digits.slice(2, 4) + "/" + digits.slice(4);
      else if (digits.length > 2) digits = digits.slice(0, 2) + "/" + digits.slice(2);
      input.value = digits;
    });
  });
  if (!start.value && !isEditing) start.value = toVN(new Date());
  document.querySelectorAll(".cf-quick [data-months]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const s = parseVN(start.value);
      if (!s) { start.focus(); return; }
      const months = +btn.dataset.months;
      const e = new Date(s.getFullYear(), s.getMonth() + months, s.getDate());
      if (e.getDate() !== s.getDate()) e.setDate(0); // 31/01 + 1 tháng → cuối tháng 2
      e.setDate(e.getDate() - 1);
      end.value = toVN(e);
    });
  });
  start.addEventListener("change", () => loadInitialMeters());

  /* ---------- Định dạng tiền ---------- */
  document.querySelectorAll("[data-money-for]").forEach((out) => {
    const input = $(out.dataset.moneyFor);
    const show = () => { out.textContent = input.value ? fmt(input.value) + " đ" : ""; };
    input.addEventListener("input", show);
    show();
  });

  /* ---------- Chỉ số điện nước ban đầu ---------- */
  const meterInputs = { electricity: $("id_initial_electricity"), water: $("id_initial_water") };
  Object.values(meterInputs).forEach((input) => {
    input.dataset.auto = input.value ? "" : "1";
    input.addEventListener("input", () => { input.dataset.auto = ""; });
  });
  function loadInitialMeters() {
    if (!room.value) return;
    const s = parseVN(start.value) || new Date();
    // Kỳ sau tháng bắt đầu để lấy cả chỉ số chốt khi khách cũ trả phòng trong tháng đó.
    const next = new Date(s.getFullYear(), s.getMonth() + 1, 1);
    const period = next.getFullYear() + "-" + pad(next.getMonth() + 1) + "-01";
    Object.entries(meterInputs).forEach(([type, input]) => {
      if (input.dataset.auto !== "1") return; // đã gõ tay thì giữ nguyên
      const url = form.dataset.previousUrl + "?room=" + encodeURIComponent(room.value) + "&meter_type=" + type + "&period=" + period;
      fetch(url, { headers: { Accept: "application/json" } })
        .then((r) => (r.ok ? r.json() : null))
        .then((data) => {
          if (data && data.previous_value !== undefined) {
            input.value = String(Number(data.previous_value));
            input.dataset.auto = "1";
          }
        })
        .catch(() => {});
    });
  }
  if (!isPosted && !isEditing && room.value) loadInitialMeters();

  /* ---------- Phí dịch vụ ---------- */
  const rowsEl = $("service-rows");
  const emptyEl = $("service-empty");
  const picker = $("service-picker");
  const payload = $("id_services_payload");
  const byId = Object.fromEntries(catalog.map((s) => [s.id, s]));
  const acService = catalog.find((s) => s.name === acName);

  function addRow(item) {
    const srv = byId[item.service_id];
    if (!srv || rowsEl.querySelector('[data-service="' + srv.id + '"]')) return;
    const tr = document.createElement("tr");
    tr.dataset.service = srv.id;
    const fixed = acService && srv.id === acService.id && selectedRoom() && selectedRoom().dataset.ac === "1";
    tr.innerHTML =
      "<td></td><td></td>" +
      '<td><input type="number" min="0" step="1000" class="form-control cf-price"></td>' +
      '<td><input type="number" min="0.01" step="any" class="form-control cf-qty"></td>' +
      "<td>" + (fixed ? '<span class="cf-fixed">Theo phòng</span>' : '<button type="button" class="cf-remove">Xóa</button>') + "</td>";
    tr.children[0].textContent = srv.name;
    tr.children[1].textContent = srv.unit_label;
    tr.querySelector(".cf-price").value = item.unit_price ?? srv.price;
    tr.querySelector(".cf-qty").value = item.quantity ?? 1;
    const remove = tr.querySelector(".cf-remove");
    if (remove) remove.addEventListener("click", () => { tr.remove(); refreshServices(); });
    rowsEl.appendChild(tr);
    refreshServices();
  }
  function refreshServices() {
    const used = new Set(Array.from(rowsEl.children).map((tr) => tr.dataset.service));
    emptyEl.hidden = used.size > 0;
    Array.from(picker.options).forEach((o) => { if (o.value) o.disabled = used.has(o.value); });
  }
  function ensureAcRow() {
    if (acService) addRow({ service_id: acService.id });
  }
  $("service-add").addEventListener("click", () => {
    if (picker.value) addRow({ service_id: picker.value });
    picker.value = "";
  });
  posted.forEach(addRow);
  if (!isPosted && !isEditing && selectedRoom() && selectedRoom().dataset.ac === "1") ensureAcRow();
  refreshServices();
  showRoomInfo();

  form.addEventListener("submit", () => {
    payload.value = JSON.stringify(Array.from(rowsEl.children).map((tr) => ({
      service_id: tr.dataset.service,
      unit_price: tr.querySelector(".cf-price").value || 0,
      quantity: tr.querySelector(".cf-qty").value || 1,
    })));
    rep.disabled = false;
  });
})();
