(function () {
  const $ = (id) => document.getElementById(id);
  const switches = ["background", "autostart", "notifications", "shortcut", "tray", "newVersions", "useComputer"];
  let last = null;

  const keyName = (key) => key.split("+").map((part) => t(`key.${part}`) === `key.${part}` ? part : t(`key.${part}`)).join("+");

  function show(view, announce) {
    for (const name of switches) $(name).checked = view[name] === true;
    $("autostart").disabled = !view.autostartPossible;
    $("autostart-help").textContent = t(view.autostartPossible ? "settings.autostart.help" : "settings.autostart.not");
    if (!$("shortcutKey").options.length) for (const key of view.keys) $("shortcutKey").add(new Option(keyName(key), key));
    $("shortcutKey").value = view.shortcutKey;
    const { state, level, wanted, plain } = view.computer;
    const on = view.useComputer === true;
    const freer = on && ["cautious", "balanced", "independent"].indexOf(wanted) > ["cautious", "balanced", "independent"].indexOf(level);
    const levels = !on ? "" : freer ? t("settings.levels", { level: t(`level.${level}`), wanted: t(`level.${wanted}`) }) : t("settings.level", { level: t(`level.${level}`) });
    $("computer-level").hidden = !on;
    $("computer-buttons").hidden = !on;
    if (!freer && document.activeElement === $("acceptLevel")) $("showCopies").focus();
    $("acceptLevel").hidden = !freer;
    const notes = { "computer-state": t(`settings.computer.${state}`) + (on && plain ? ` ${t("settings.computer.plain")}` : ""), "computer-level": levels, "notifications-help": t(`settings.line.${view.notifications ? view.line : "off"}`), "shortcut-help": t(`settings.shortcut.${view.shortcutState}`, { key: keyName(view.shortcutKey) }) };
    for (const [id, text] of Object.entries(notes)) {
      const changed = last && $(id).textContent !== text;
      $(id).textContent = text;
      // what a switch led to is said once; its own state the screen reader says by itself
      if (changed && (announce || id.startsWith("computer-"))) $("status").textContent = text;
    }
    last = view;
  }

  const load = async (announce) => show(await window.puckWindow.settings(), announce);
  async function set(name, value) {
    $("problem").textContent = "";
    $("status").textContent = "";
    try {
      show(await window.puckWindow.set(name, value), true);
    } catch {
      setTimeout(() => { $("problem").textContent = t("settings.failed"); }, 60);
      if (last) show(last, false);
    }
  }
  for (const name of switches) $(name).addEventListener("change", (event) => void set(name, event.target.checked));
  $("shortcutKey").addEventListener("change", (event) => void set("shortcutKey", event.target.value));
  $("acceptLevel").addEventListener("click", () => void window.puckWindow.acceptLevel());
  $("showCopies").addEventListener("click", async () => {
    $("status").textContent = "";
    if (!(await window.puckWindow.showCopies())) $("status").textContent = t("settings.noCopies");
  });
  $("close").addEventListener("click", () => void window.puckWindow.close());
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") void window.puckWindow.close(); });
  window.puckWindow.onSettings(() => void load(false));
  void load(false).then(() => $("background").focus());
})();
