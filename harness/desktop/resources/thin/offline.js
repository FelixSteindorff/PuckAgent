(function () {
  const $ = (id) => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const known = ["unreachable", "certificate", "redirect", "server", "not_puck"];
  const status = $("status"), retry = $("retry"), reason = $("reason");
  let busy = false;

  const why = (key) => { reason.textContent = t(`error.${known.includes(key) ? key : "unreachable"}`); };
  why(params.get("reason"));
  $("server").textContent = t("offline.server", { origin: params.get("origin") ?? "" });
  status.textContent = t("offline.auto");
  retry.focus();

  const back = () => {
    busy = true;
    status.textContent = t("offline.back");
  };
  // the app tries by itself and stays silent about it until it works
  window.puckWindow.onBack(back);
  retry.addEventListener("click", async () => {
    if (busy) return;
    busy = true;
    status.textContent = t("offline.trying");
    let result;
    try {
      result = await window.puckWindow.retry();
    } catch {
      result = { error: "unreachable" };
    }
    if (result.ok) return back();
    busy = false;
    why(result.error);
    status.textContent = t("offline.still");
  });
  $("change").addEventListener("click", () => void window.puckWindow.changeAddress());
})();
