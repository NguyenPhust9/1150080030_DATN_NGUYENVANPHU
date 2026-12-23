// Popup xác nhận dùng chung, thay cho hộp confirm() mặc định của trình duyệt.
// Cách dùng: <form data-confirm="Nội dung câu hỏi?" data-confirm-ok="Chữ trên nút đồng ý (tùy chọn)">
(() => {
  const dialog = document.getElementById("confirm-dialog");
  if (!dialog || typeof dialog.showModal !== "function") return;
  const message = dialog.querySelector("[data-confirm-message]");
  const okButton = dialog.querySelector("[data-confirm-accept]");
  const cancelButton = dialog.querySelector("[data-confirm-cancel]");
  let resolveCurrent = null;

  const close = (result) => {
    if (dialog.open) dialog.close();
    if (resolveCurrent) { resolveCurrent(result); resolveCurrent = null; }
  };

  const ask = (text, okLabel, danger) => new Promise((resolve) => {
    resolveCurrent = resolve;
    message.textContent = text;
    okButton.textContent = okLabel || "Xác nhận";
    okButton.classList.toggle("is-danger", Boolean(danger));
    dialog.showModal();
    okButton.focus();
  });

  okButton.addEventListener("click", () => close(true));
  cancelButton.addEventListener("click", () => close(false));
  dialog.addEventListener("cancel", (event) => { event.preventDefault(); close(false); });
  dialog.addEventListener("click", (event) => { if (event.target === dialog) close(false); });

  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement) || !form.dataset.confirm) return;
    if (form.dataset.confirmed === "1") { delete form.dataset.confirmed; return; }
    event.preventDefault();
    event.stopImmediatePropagation();
    const submitter = event.submitter;
    ask(form.dataset.confirm, form.dataset.confirmOk, "confirmDanger" in form.dataset).then((ok) => {
      if (!ok) return;
      form.dataset.confirmed = "1";
      if (submitter && submitter.form === form) form.requestSubmit(submitter);
      else form.requestSubmit();
    });
  }, true);

  window.appConfirm = ask;
})();
