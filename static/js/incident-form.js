document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("incident-form");
  if (!form) return;
  const drop = document.getElementById("incident-drop");
  const input = document.getElementById("incident-files");
  const previews = document.getElementById("incident-previews");
  const status = document.getElementById("incident-status");
  const statusText = document.getElementById("incident-status-text");
  const progress = document.getElementById("incident-progress");
  const payload = document.getElementById("incident-media-payload");
  const submit = document.getElementById("incident-submit");
  const maxFiles = Number(form.dataset.maxFiles) || 6;
  const maxImage = (Number(form.dataset.maxImageMb) || 10) * 1024 * 1024;
  const maxVideo = (Number(form.dataset.maxVideoMb) || 100) * 1024 * 1024;
  const IMAGE_TYPES = ["image/jpeg", "image/png", "image/webp"];
  const VIDEO_TYPES = ["video/mp4", "video/webm", "video/quicktime"];
  const items = []; // { file, type, url, result }
  let busy = false;

  function showStatus(text, isError = false) {
    status.hidden = false;
    status.classList.toggle("error", isError);
    statusText.textContent = text;
  }
  function hideStatus() {
    status.hidden = true;
    progress.hidden = true;
  }

  function render() {
    previews.replaceChildren();
    items.forEach((item, index) => {
      const box = document.createElement("div");
      box.className = "inc-preview" + (item.result ? " done" : "");
      const media = document.createElement(item.type === "image" ? "img" : "video");
      media.src = item.url;
      if (item.type === "image") media.alt = item.file.name;
      else { media.muted = true; media.preload = "metadata"; }
      const badge = document.createElement("em");
      badge.className = "inc-badge";
      badge.textContent = item.type === "image" ? "Ảnh" : "Video";
      const name = document.createElement("span");
      name.textContent = item.file.name;
      name.title = item.file.name;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.textContent = "×";
      remove.setAttribute("aria-label", `Bỏ ${item.file.name}`);
      remove.addEventListener("click", () => {
        if (busy) return;
        URL.revokeObjectURL(item.url);
        items.splice(index, 1);
        render();
      });
      box.append(media, badge, name, remove);
      previews.append(box);
    });
  }

  function addFiles(files) {
    const errors = [];
    [...files].forEach(file => {
      const type = IMAGE_TYPES.includes(file.type) ? "image" : VIDEO_TYPES.includes(file.type) ? "video" : null;
      if (!type) { errors.push(`${file.name}: định dạng không hỗ trợ`); return; }
      if (!file.size) { errors.push(`${file.name}: tệp rỗng`); return; }
      if (file.size > (type === "image" ? maxImage : maxVideo)) {
        errors.push(`${file.name}: vượt ${type === "image" ? form.dataset.maxImageMb : form.dataset.maxVideoMb} MB`);
        return;
      }
      if (items.some(item => item.file.name === file.name && item.file.size === file.size && item.file.lastModified === file.lastModified)) return;
      if (items.length >= maxFiles) { errors.push(`Chỉ được đính kèm tối đa ${maxFiles} tệp`); return; }
      items.push({ file, type, url: URL.createObjectURL(file), result: null });
    });
    render();
    if (errors.length) showStatus([...new Set(errors)].join(" · "), true);
    else hideStatus();
  }

  drop.addEventListener("click", () => { if (!busy) input.click(); });
  drop.addEventListener("keydown", event => {
    if ((event.key === "Enter" || event.key === " ") && !busy) { event.preventDefault(); input.click(); }
  });
  input.addEventListener("change", () => { addFiles(input.files); input.value = ""; });
  ["dragenter", "dragover"].forEach(name => drop.addEventListener(name, event => {
    event.preventDefault();
    drop.classList.add("dragover");
  }));
  ["dragleave", "drop"].forEach(name => drop.addEventListener(name, () => drop.classList.remove("dragover")));
  drop.addEventListener("drop", event => {
    event.preventDefault();
    if (!busy && event.dataTransfer?.files?.length) addFiles(event.dataTransfer.files);
  });

  async function getSignature() {
    const body = new FormData();
    body.append("scope", "incidents");
    let response;
    try {
      response = await fetch(form.dataset.uploadSignatureUrl, {
        method: "POST",
        credentials: "same-origin",
        headers: { "X-CSRFToken": form.querySelector("[name=csrfmiddlewaretoken]").value },
        body,
      });
    } catch {
      throw new Error("Không kết nối được máy chủ để tải tệp. Kiểm tra mạng rồi thử lại.");
    }
    if (response.redirected || response.status === 401 || response.status === 403) {
      throw new Error("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.");
    }
    const data = await response.json().catch(() => null);
    if (!response.ok || !data?.signature) throw new Error(data?.error || "Không chuẩn bị được phiên tải tệp. Vui lòng thử lại.");
    return data;
  }

  function upload(item, index, total) {
    return getSignature().then(signature => new Promise((resolve, reject) => {
      const body = new FormData();
      body.append("file", item.file);
      ["api_key", "timestamp", "signature", "folder"].forEach(key => body.append(key, signature[key]));
      const request = new XMLHttpRequest();
      request.open("POST", `https://api.cloudinary.com/v1_1/${encodeURIComponent(signature.cloud_name)}/${item.type}/upload`);
      request.responseType = "json";
      request.timeout = 10 * 60 * 1000;
      progress.hidden = false;
      progress.value = 0;
      showStatus(`Đang tải tệp ${index}/${total}: ${item.file.name} — 0%`);
      request.upload.addEventListener("progress", event => {
        if (!event.lengthComputable) return;
        const percent = Math.min(100, Math.round(event.loaded / event.total * 100));
        progress.value = percent;
        statusText.textContent = `Đang tải tệp ${index}/${total}: ${item.file.name} — ${percent}%`;
      });
      request.addEventListener("load", () => {
        const data = request.response;
        if (request.status < 200 || request.status >= 300 || !data?.secure_url || !data.public_id) {
          reject(new Error(`Không tải được ${item.file.name}: ${data?.error?.message || `lỗi ${request.status}`}. Bấm Gửi để thử lại.`));
          return;
        }
        resolve({ media_type: item.type, url: data.secure_url, public_id: data.public_id, format: data.format || "", bytes: data.bytes || item.file.size });
      });
      const fail = text => () => reject(new Error(`${text} khi tải ${item.file.name}. Bấm Gửi để thử lại.`));
      request.addEventListener("error", fail("Mất kết nối"));
      request.addEventListener("timeout", fail("Quá thời gian chờ"));
      request.addEventListener("abort", fail("Đã dừng"));
      request.send(body);
    }));
  }

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (busy) return;
    if (!form.querySelector('input[name="category"]:checked')) {
      showStatus("Vui lòng chọn loại sự cố.", true);
      form.querySelector(".inc-categories")?.scrollIntoView({ behavior: "smooth", block: "center" });
      return;
    }
    const missing = [...form.querySelectorAll("select[required], input[required]:not([type=radio]), textarea[required]")].find(field => !field.value.trim());
    if (missing) {
      const label = form.querySelector(`label[for="${missing.id}"]`)?.textContent.replace("*", "").trim() || "các ô bắt buộc";
      showStatus(`Vui lòng ${missing.tagName === "SELECT" ? "chọn" : "nhập"} ${label.toLowerCase()}.`, true);
      missing.focus();
      return;
    }
    busy = true;
    submit.disabled = true;
    form.setAttribute("aria-busy", "true");
    try {
      const pending = items.filter(item => !item.result);
      let done = 0;
      for (const item of items) {
        if (item.result) continue;
        done += 1;
        item.result = await upload(item, done, pending.length);
        render();
      }
      payload.value = JSON.stringify(items.map(item => item.result));
      showStatus(items.length ? "Tải tệp xong. Đang gửi yêu cầu..." : "Đang gửi yêu cầu...");
      progress.hidden = true;
      HTMLFormElement.prototype.submit.call(form);
    } catch (error) {
      showStatus(error.message, true);
      progress.hidden = true;
      submit.disabled = false;
      form.removeAttribute("aria-busy");
      busy = false;
    }
  });
});
