// A question or a piece of news in a window of its own. Electron's own message boxes are drawn by
// GTK and stay outside the tree a screen reader reads; this page is inside it.
(function () {
  const params = new URLSearchParams(location.search);
  const buttons = params.getAll("button");
  document.documentElement.lang = params.get("lang") ?? "en";
  document.title = params.get("title") ?? "Puck";
  document.getElementById("title").textContent = document.title;
  document.getElementById("text").textContent = params.get("text") ?? "";
  buttons.forEach((word, index) => {
    const el = document.createElement("button");
    el.type = "button";
    el.textContent = word;
    el.setAttribute("aria-describedby", "text");
    if (index === 0) el.className = "first";
    el.addEventListener("click", () => void window.puckWindow.answer(index));
    document.getElementById("buttons").append(el);
  });
  document.querySelector("button").focus();
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") void window.puckWindow.close(); });
})();
