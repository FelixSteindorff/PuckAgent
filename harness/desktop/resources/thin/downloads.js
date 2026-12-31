(function () {
  const $ = (id) => document.getElementById(id);

  function button(item, word, act) {
    const el = document.createElement("button");
    el.type = "button";
    el.id = `${act}-${item.id}`;
    el.textContent = t(word);
    el.setAttribute("aria-label", `${t(word)}: ${item.name}`);
    el.addEventListener("click", async () => {
      $("problem").textContent = "";
      const done = await window.puckWindow[act](item.id).catch(() => false);
      if (!done) $("problem").textContent = t("downloads.gone", { name: item.name });
    });
    return el;
  }

  function show(items) {
    const focused = document.activeElement?.id;
    $("empty").hidden = items.length > 0;
    $("list").hidden = items.length === 0;
    $("list").replaceChildren(...items.map((item) => {
      const row = document.createElement("li");
      const name = document.createElement("p");
      name.textContent = item.name;
      const state = document.createElement("p");
      state.className = "muted";
      state.textContent = t(item.state === "done" && !item.there ? "downloads.moved" : item.state === "done" && !item.opens ? "downloads.folder" : `downloads.${item.state}`);
      row.append(name, state);
      if (item.there) {
        const buttons = document.createElement("div");
        buttons.className = "buttons";
        if (item.opens) buttons.append(button(item, "downloads.open", "openDownload"));
        buttons.append(button(item, "downloads.show", "showDownload"));
        row.append(buttons);
      }
      return row;
    }));
    // the list is drawn anew; the focus stays on the same button
    if (focused && focused !== "title") $(focused)?.focus();
  }

  const load = async () => show(await window.puckWindow.downloads());
  $("close").addEventListener("click", () => void window.puckWindow.close());
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") void window.puckWindow.close(); });
  window.puckWindow.onDownloads(() => void load());
  void load().then(() => (document.querySelector("li button") ?? $("title")).focus());
})();
