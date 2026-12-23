/* Thao tác hóa đơn (theo QL_PhongTro): xem nhanh, thanh toán toàn phần / một phần,
   sao chép ảnh hóa đơn, xuất PDF (html2canvas + jsPDF, chỉ tải khi cần) và tải HTML. */
(function () {
  const script = document.currentScript;
  const VENDOR = { h2c: script.dataset.h2c, jspdf: script.dataset.jspdf };
  const fmt = (n) => Math.round(Number(n) || 0).toLocaleString("vi-VN") + " đ";

  // Đưa popup ra ngay dưới <body> để style bảng của khu quản trị không đè lên tờ hóa đơn.
  document.querySelectorAll("dialog.inv-dialog").forEach((dlg) => document.body.appendChild(dlg));

  /* ---------- Thông báo nhỏ ---------- */
  function toast(text, isError) {
    let stack = document.querySelector(".toast-stack");
    if (!stack) {
      stack = document.createElement("div");
      stack.className = "toast-stack";
      stack.setAttribute("aria-live", "polite");
      document.body.appendChild(stack);
    }
    const el = document.createElement("div");
    el.className = "toast" + (isError ? " error" : "");
    el.innerHTML = '<span></span><button type="button" aria-label="Đóng">✕</button>';
    el.querySelector("span").textContent = text;
    el.querySelector("button").addEventListener("click", () => el.remove());
    stack.appendChild(el);
    setTimeout(() => { el.classList.add("hiding"); setTimeout(() => el.remove(), 250); }, 3500);
  }

  /* ---------- Dựng ảnh tờ hóa đơn (dùng chung cho PDF và sao chép ảnh) ---------- */
  const loaded = {};
  function loadScript(src) {
    if (!loaded[src]) {
      loaded[src] = new Promise((resolve, reject) => {
        const s = document.createElement("script");
        s.src = src; s.onload = resolve; s.onerror = () => reject(new Error("Không tải được " + src));
        document.head.appendChild(s);
      });
    }
    return loaded[src];
  }
  async function renderSheet(source) {
    const holder = document.createElement("div");
    holder.style.cssText = "position:fixed;left:-10000px;top:0;width:800px;padding:32px;background:#fff;";
    try {
      await loadScript(VENDOR.h2c);
      if (typeof source === "string") {
        const res = await fetch(source, { headers: { Accept: "text/html" }, credentials: "same-origin" });
        if (!res.ok) throw new Error(res.status);
        holder.innerHTML = await res.text();
      } else {
        holder.appendChild(source.cloneNode(true));
      }
      document.body.appendChild(holder);
      return await window.html2canvas(holder, { scale: 2, useCORS: true, backgroundColor: "#ffffff" });
    } finally {
      holder.remove();
    }
  }
  function busy(button, text) {
    if (!button) return () => {};
    button.disabled = true;
    const label = button.innerHTML;
    button.innerHTML = text;
    return () => { button.disabled = false; button.innerHTML = label; };
  }

  /* ---------- Sao chép hình ảnh hóa đơn ---------- */
  async function copyImage(source, code, button) {
    const done = busy(button, "Đang tạo ảnh...");
    const blobPromise = renderSheet(source).then((canvas) => new Promise((resolve, reject) => {
      canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("toBlob"))), "image/png");
    }));
    try {
      if (!navigator.clipboard || !window.ClipboardItem) throw new Error("clipboard-unsupported");
      // Truyền Promise vào ClipboardItem để trình duyệt giữ quyền ghi clipboard trong lúc dựng ảnh.
      await navigator.clipboard.write([new ClipboardItem({ "image/png": blobPromise })]);
      toast("Đã sao chép hình ảnh! Dán (Ctrl+V) vào Zalo, Messenger...");
    } catch (err) {
      try {
        const blob = await blobPromise;
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `${code}.png`;
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(a.href), 1000);
        toast("Trình duyệt không cho sao chép ảnh, đã tải ảnh về máy.");
      } catch (e2) {
        console.error(e2);
        toast("Có lỗi xảy ra khi tạo ảnh", true);
      }
    } finally {
      done();
    }
  }

  /* ---------- Xuất PDF ---------- */
  async function exportPdf(source, code, button) {
    const done = busy(button, "Đang xuất...");
    try {
      const [canvas] = await Promise.all([renderSheet(source), loadScript(VENDOR.jspdf)]);
      const { jsPDF } = window.jspdf;
      const pdf = new jsPDF("p", "mm", "a4");
      const pageW = 210, pageH = 297;
      const imgH = (canvas.height * pageW) / canvas.width;
      const img = canvas.toDataURL("image/jpeg", 0.92);
      let left = imgH, pos = 0;
      pdf.addImage(img, "JPEG", 0, pos, pageW, imgH);
      left -= pageH;
      while (left > 0) {
        pos -= pageH;
        pdf.addPage();
        pdf.addImage(img, "JPEG", 0, pos, pageW, imgH);
        left -= pageH;
      }
      pdf.save(`${code}.pdf`);
      toast("Đã xuất file PDF!");
    } catch (err) {
      console.error(err);
      toast("Có lỗi xảy ra khi xuất PDF", true);
    } finally {
      done();
    }
  }

  /* ---------- Popup xem nhanh ---------- */
  const viewDlg = document.getElementById("invoice-view-dialog");
  let current = null;
  async function openView(data) {
    current = data;
    const body = viewDlg.querySelector("[data-view-body]");
    viewDlg.querySelector("[data-view-code]").textContent = data.code;
    body.innerHTML = '<p class="inv-dialog-loading">Đang tải hóa đơn...</p>';
    viewDlg.querySelector("[data-view-html]").href = data.htmlUrl;
    viewDlg.querySelector("[data-view-detail]").href = data.detailUrl;
    viewDlg.showModal();
    try {
      const res = await fetch(data.sheetUrl, { headers: { Accept: "text/html" }, credentials: "same-origin" });
      if (!res.ok) throw new Error(res.status);
      body.innerHTML = await res.text();
    } catch (err) {
      body.innerHTML = '<p class="inv-dialog-loading">Không tải được hóa đơn.</p>';
    }
  }

  /* ---------- Popup thanh toán ---------- */
  const payDlg = document.getElementById("invoice-pay-dialog");
  function openPay(data) {
    const form = payDlg.querySelector("form");
    form.action = data.payUrl;
    payDlg.querySelector("[data-pay-code]").textContent = data.code;
    payDlg.querySelector("[data-pay-period]").textContent = data.period;
    payDlg.querySelector("[data-pay-total]").textContent = fmt(data.total);
    payDlg.querySelector("[data-pay-paid]").textContent = fmt(data.paid);
    payDlg.querySelector("[data-pay-balance]").textContent = fmt(data.balance);
    payDlg.querySelector("[data-pay-max]").textContent = fmt(data.balance);
    form.dataset.balance = data.balance;
    form.dataset.qrUrl = data.qrUrl || "";
    form.dataset.code = data.code;
    form.reset();
    form.querySelector("[name=paid_date]").value = form.dataset.today;
    setMode(form, "full");
    syncBank(form);
    payDlg.showModal();
  }
  // Mã VietQR theo số tiền đang nhập (tải lại ảnh sau khi ngừng gõ).
  let qrTimer = null;
  function updateQr(form) {
    const img = form.querySelector("[data-pay-qr]");
    if (!img || !form.dataset.qrUrl) return;
    clearTimeout(qrTimer);
    const amount = Math.round(Number(form.querySelector("[name=amount]").value) || 0);
    const balance = Math.round(Number(form.dataset.balance || 0));
    const valid = amount > 0 && amount <= balance;
    form.querySelector("[data-pay-qr-amount]").textContent = valid ? fmt(amount) : "—";
    form.querySelector("[data-pay-qr-info]").textContent = form.dataset.code || "";
    img.style.opacity = valid ? "1" : ".25";
    if (!valid || form.querySelector("[data-pay-transfer]").hidden) return;
    qrTimer = setTimeout(() => { img.src = `${form.dataset.qrUrl}?amount=${amount}`; }, 300);
  }
  function setMode(form, mode) {
    const amount = form.querySelector("[name=amount]");
    const balance = Number(form.dataset.balance || 0);
    form.querySelectorAll("[name=mode]").forEach((r) => { r.checked = r.value === mode; r.closest("label").classList.toggle("is-active", r.checked); });
    if (mode === "full") {
      amount.value = Math.round(balance);
      amount.readOnly = true;
    } else {
      amount.readOnly = false;
      if (Number(amount.value) >= balance) amount.value = "";
      amount.max = Math.max(balance - 1, 1);
      amount.focus();
    }
    form.querySelector("[data-pay-amount-text]").textContent = amount.value ? fmt(amount.value) : "";
    updateQr(form);
  }
  function syncBank(form) {
    const method = form.querySelector("[name=method]").value;
    form.querySelector("[data-pay-transfer]").hidden = !(method === "transfer" || method === "ewallet");
    updateQr(form);
  }
  if (payDlg) {
    const form = payDlg.querySelector("form");
    form.addEventListener("change", (e) => {
      if (e.target.name === "mode") setMode(form, e.target.value);
      if (e.target.name === "method") syncBank(form);
    });
    form.querySelector("[name=amount]").addEventListener("input", (e) => {
      form.querySelector("[data-pay-amount-text]").textContent = e.target.value ? fmt(e.target.value) : "";
      updateQr(form);
    });
    form.addEventListener("submit", (e) => {
      const amount = Number(form.querySelector("[name=amount]").value);
      const balance = Number(form.dataset.balance || 0);
      const mode = form.querySelector("[name=mode]:checked").value;
      const err = !amount || amount <= 0 ? "Nhập số tiền thanh toán."
        : mode === "partial" && amount >= balance ? "Thanh toán một phần phải nhỏ hơn số còn nợ." : "";
      if (err) { e.preventDefault(); toast(err, true); return; }
      form.querySelector("[type=submit]").disabled = true;
    });
    syncBank(form);
  }

  /* ---------- Menu ⋯ của từng dòng ---------- */
  function closeMenus(except) {
    document.querySelectorAll("details.inv-menu[open]").forEach((d) => { if (d !== except) d.open = false; });
  }
  document.addEventListener("toggle", (e) => {
    const menu = e.target;
    if (!(menu instanceof HTMLDetailsElement) || !menu.classList.contains("inv-menu") || !menu.open) return;
    closeMenus(menu);
    const list = menu.querySelector(".inv-menu-list");
    const rect = menu.querySelector("summary").getBoundingClientRect();
    list.style.top = Math.min(rect.bottom + 4, window.innerHeight - list.offsetHeight - 8) + "px";
    list.style.left = Math.max(rect.right - list.offsetWidth, 8) + "px";
  }, true);
  document.addEventListener("click", (e) => { if (!e.target.closest("details.inv-menu")) closeMenus(); });
  window.addEventListener("scroll", () => closeMenus(), true);

  /* ---------- Bấm các nút thao tác ---------- */
  document.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-invoice-action]");
    if (!btn) return;
    const host = btn.closest("[data-invoice]") || btn;
    const data = host.dataset.invoice ? JSON.parse(host.dataset.invoice) : current;
    const action = btn.dataset.invoiceAction;
    if (action === "html") { closeMenus(); return; } // liên kết tải trực tiếp
    e.preventDefault();
    closeMenus();
    if (action === "view") openView(data);
    else if (action === "pay") { if (viewDlg && viewDlg.open) viewDlg.close(); openPay(data); }
    else if (action === "copy-image" || action === "pdf") {
      const page = btn.dataset.pdfSource === "page" ? document.querySelector(".inv-sheet") : null;
      const source = page || data.sheetUrl;
      const fileName = `${data.filePrefix || "hoa-don"}-${data.code}`;
      if (action === "pdf") exportPdf(source, fileName, btn);
      else copyImage(source, fileName, btn);
    }
    else if (action === "close") btn.closest("dialog").close();
  });

  document.querySelectorAll("dialog.inv-dialog").forEach((dlg) => {
    dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });
  });
})();
