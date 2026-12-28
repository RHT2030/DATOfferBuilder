const dialog = document.querySelector("dialog");
document.querySelectorAll("[data-preview]").forEach((button) => {
  button.addEventListener("click", () => dialog.showModal());
});
dialog?.addEventListener("click", (event) => {
  if (event.target === dialog) dialog.close();
});
