/* Khách thuê: popup "Tôi đã chuyển khoản" (tải ảnh biên lai lên Cloudinary rồi gửi form). */
document.addEventListener("DOMContentLoaded", () => {
  const dialog = document.getElementById("claim-dialog");
  const form = document.getElementById("claim-form");
  if (!dialog || !form) return;
  const fileInput = document.getElementById("claim-receipt");
  const preview = document.getElementById("claim-receipt-preview");
  const status = document.getElementById("claim-status");
  const submit = document.getElementById("claim-submit");
  const MAX_BYTES = 10 * 1024 * 1024;
  let previewUrl = "";
  let busy = false;

  document.querySelectorAll("[data-claim-open]").forEach((btn) => btn.addEventListener("click", () => dialog.showModal()));
  dialog.querySelectorAll("[data-claim-close]").forEach((btn) => btn.addEventListener("click", () => { if (!busy) dialog.close(); }));
  dialog.addEventListener("click", (e) => { if (e.target === dialog && !busy) dialog.close(); });

  const money = form.querySelector("[data-money]");
  money.addEventListener("input", () => {
    const digits = money.value.replace(/\D/g, "").slice(0, 12);
    money.value = digits ? Number(digits).toLocaleString("vi-VN") : "";
  });

  function say(text, isError = false) {
    status.hidden = !text;
    status.textContent = text;
    status.classList.toggle("error", isError);
  }

  fileInput.addEventListener("change", () => {
    const file = fileInput.files[0];
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = "";
    preview.hidden = true;
    say("");
    if (!file) return;
    if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) { fileInput.value = ""; say("Ảnh biên lai phải là JPG, PNG hoặc WEBP.", true); return; }
    if (file.size > MAX_BYTES) { fileInput.value = ""; say("Ảnh biên lai tối đa 10 MB.", true); return; }
    previewUrl = URL.createObjectURL(file);
    preview.src = previewUrl;
    preview.hidden = false;
  });

  async function uploadReceipt(file) {
    const body = new FormData();
    body.append("scope", "receipts");
    const res = await fetch(form.dataset.uploadSignatureUrl, {
      method: "POST", credentials: "same-origin", body,
      headers: { "X-CSRFToken": form.querySelector("[name=csrfmiddlewaretoken]").value },
    }).catch(() => null);
    const sig = res ? await res.json().catch(() => null) : null;
    if (!res || !res.ok || !sig?.signature) throw new Error(sig?.error || "Không chuẩn bị được việc tải ảnh. Vui lòng thử lại.");
    const upload = new FormData();
    upload.append("file", file);
    ["api_key", "timestamp", "signature", "folder"].forEach((k) => upload.append(k, sig[k]));
    const up = await fetch(`https://api.cloudinary.com/v1_1/${encodeURIComponent(sig.cloud_name)}/image/upload`, { method: "POST", body: upload }).catch(() => null);
    const data = up ? await up.json().catch(() => null) : null;
    if (!up || !up.ok || !data?.secure_url) throw new Error(`Không tải được ảnh biên lai${data?.error?.message ? ": " + data.error.message : ""}.`);
    return data;
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (busy) return;
    if (!money.value.replace(/\D/g, "")) { say("Vui lòng nhập số tiền đã chuyển.", true); money.focus(); return; }
    busy = true;
    submit.disabled = true;
    try {
      const file = fileInput.files[0];
      if (file && !document.getElementById("claim-receipt-url").value) {
        say("Đang tải ảnh biên lai...");
        const data = await uploadReceipt(file);
        document.getElementById("claim-receipt-url").value = data.secure_url;
        document.getElementById("claim-receipt-id").value = data.public_id;
      }
      say("Đang gửi...");
      HTMLFormElement.prototype.submit.call(form);
    } catch (err) {
      say(err.message, true);
      busy = false;
      submit.disabled = false;
    }
  });
});
