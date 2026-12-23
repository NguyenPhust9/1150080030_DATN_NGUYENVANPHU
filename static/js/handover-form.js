document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("handover-form");
  if (!form) return;
  const list = document.getElementById("ho-items");
  const template = document.getElementById("ho-item-template");
  const photos = document.getElementById("ho-photos");
  const drop = document.getElementById("ho-drop");
  const input = document.getElementById("ho-files");
  const payload = document.getElementById("ho-photo-payload");
  const status = document.getElementById("ho-status");
  const statusText = document.getElementById("ho-status-text");
  const progress = document.getElementById("ho-progress");
  const submit = document.getElementById("ho-submit");
  const maxPhotos = Number(form.dataset.maxPhotos) || 12;
  const TYPES = ["image/jpeg", "image/png", "image/webp"];
  const pending = []; // { file, url, result, box }
  let busy = false;

  const showStatus = (text, isError = false) => {
    status.hidden = false;
    status.classList.toggle("error", isError);
    statusText.textContent = text;
  };

  // --- Danh sách tài sản ---
  const paint = select => { select.dataset.cond = select.value; };
  list.addEventListener("change", event => { if (event.target.matches("select")) paint(event.target); });
  list.addEventListener("click", event => {
    const button = event.target.closest(".ho-remove");
    if (!button) return;
    const rows = list.querySelectorAll(".ho-item:not(.ho-item-head)");
    if (rows.length <= 1) { showStatus("Cần ít nhất một tài sản.", true); return; }
    button.closest(".ho-item").remove();
  });
  document.getElementById("ho-add-item").addEventListener("click", () => {
    const row = template.content.firstElementChild.cloneNode(true);
    list.append(row);
    row.querySelector("input").focus();
  });

  // --- Ảnh ---
  const keptCount = () => photos.querySelectorAll('input[name="keep_photo"]:checked').length;
  photos.addEventListener("change", event => {
    if (event.target.name === "keep_photo") event.target.closest(".ho-photo").classList.toggle("kept", event.target.checked);
  });

  function addFiles(files) {
    const errors = [];
    [...files].forEach(file => {
      if (!TYPES.includes(file.type)) { errors.push(`${file.name}: chỉ nhận ảnh JPG/PNG/WebP`); return; }
      if (file.size > 10 * 1024 * 1024) { errors.push(`${file.name}: vượt 10 MB`); return; }
      if (keptCount() + pending.length >= maxPhotos) { errors.push(`Tối đa ${maxPhotos} ảnh`); return; }
      const item = { file, url: URL.createObjectURL(file), result: null };
      const box = document.createElement("div");
      box.className = "ho-photo new";
      const img = document.createElement("img");
      img.src = item.url;
      img.alt = file.name;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.textContent = "×";
      remove.setAttribute("aria-label", `Bỏ ${file.name}`);
      remove.addEventListener("click", () => {
        if (busy) return;
        URL.revokeObjectURL(item.url);
        pending.splice(pending.indexOf(item), 1);
        box.remove();
      });
      box.append(img, remove);
      item.box = box;
      photos.append(box);
      pending.push(item);
    });
    if (errors.length) showStatus([...new Set(errors)].join(" · "), true);
    else status.hidden = true;
  }

  drop.addEventListener("click", () => { if (!busy) input.click(); });
  drop.addEventListener("keydown", event => {
    if ((event.key === "Enter" || event.key === " ") && !busy) { event.preventDefault(); input.click(); }
  });
  input.addEventListener("change", () => { addFiles(input.files); input.value = ""; });
  ["dragenter", "dragover"].forEach(name => drop.addEventListener(name, event => { event.preventDefault(); drop.classList.add("dragover"); }));
  ["dragleave", "drop"].forEach(name => drop.addEventListener(name, () => drop.classList.remove("dragover")));
  drop.addEventListener("drop", event => {
    event.preventDefault();
    if (!busy && event.dataTransfer?.files?.length) addFiles(event.dataTransfer.files);
  });

  async function signature() {
    const body = new FormData();
    body.append("scope", "handovers");
    let response;
    try {
      response = await fetch(form.dataset.uploadSignatureUrl, {
        method: "POST", credentials: "same-origin",
        headers: { "X-CSRFToken": form.querySelector("[name=csrfmiddlewaretoken]").value }, body,
      });
    } catch {
      throw new Error("Không kết nối được máy chủ để tải ảnh. Kiểm tra mạng rồi thử lại.");
    }
    if (response.redirected || response.status === 401 || response.status === 403) throw new Error("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
    const data = await response.json().catch(() => null);
    if (!response.ok || !data?.signature) throw new Error(data?.error || "Không chuẩn bị được phiên tải ảnh.");
    return data;
  }

  function upload(item, index, total) {
    return signature().then(sig => new Promise((resolve, reject) => {
      const body = new FormData();
      body.append("file", item.file);
      ["api_key", "timestamp", "signature", "folder"].forEach(key => body.append(key, sig[key]));
      const request = new XMLHttpRequest();
      request.open("POST", `https://api.cloudinary.com/v1_1/${encodeURIComponent(sig.cloud_name)}/image/upload`);
      request.responseType = "json";
      progress.hidden = false;
      progress.value = 0;
      showStatus(`Đang tải ảnh ${index}/${total}…`);
      request.upload.addEventListener("progress", event => {
        if (event.lengthComputable) progress.value = Math.round(event.loaded / event.total * 100);
      });
      request.addEventListener("load", () => {
        const data = request.response;
        if (request.status < 200 || request.status >= 300 || !data?.secure_url) {
          reject(new Error(`Không tải được ${item.file.name}: ${data?.error?.message || `lỗi ${request.status}`}.`));
          return;
        }
        resolve({ url: data.secure_url, public_id: data.public_id });
      });
      request.addEventListener("error", () => reject(new Error(`Mất kết nối khi tải ${item.file.name}.`)));
      request.send(body);
    }));
  }

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (busy) return;
    const date = form.querySelector('[name="handover_date"]');
    if (!date.value.trim()) { showStatus("Vui lòng nhập ngày bàn giao.", true); date.focus(); return; }
    if (![...form.querySelectorAll('[name="item_name"]')].some(field => field.value.trim())) {
      showStatus("Cần ít nhất một tài sản trong danh sách.", true); return;
    }
    busy = true;
    submit.disabled = true;
    try {
      const todo = pending.filter(item => !item.result);
      let done = 0;
      for (const item of todo) {
        done += 1;
        item.result = await upload(item, done, todo.length);
        item.box.classList.add("done");
      }
      payload.value = JSON.stringify(pending.map(item => item.result));
      showStatus("Đang lưu biên bản…");
      progress.hidden = true;
      HTMLFormElement.prototype.submit.call(form);
    } catch (error) {
      showStatus(error.message, true);
      progress.hidden = true;
      submit.disabled = false;
      busy = false;
    }
  });
});
