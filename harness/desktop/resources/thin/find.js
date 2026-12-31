(function () {
  const $ = (id) => document.getElementById(id);
  const input = $("text");
  let searched = "";
  const go = (forward) => {
    const text = input.value.trim();
    if (!text) return;
    void window.puckWindow.find(text, forward, text === searched);
    searched = text;
  };
  window.puckWindow.onFound(({ at, of }) => {
    const said = of ? t("find.found", { at, of }) : t("find.none");
    $("status").textContent = "";
    setTimeout(() => { $("status").textContent = said; }, 60);
  });
  $("form").addEventListener("submit", (event) => { event.preventDefault(); go(true); });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && event.shiftKey) {
      event.preventDefault();
      go(false);
    }
  });
  $("previous").addEventListener("click", () => go(false));
  $("close").addEventListener("click", () => void window.puckWindow.close());
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") void window.puckWindow.close(); });
  input.focus();
})();
