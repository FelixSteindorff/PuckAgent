// The PIN for a purchase or a deletion for good, and for changing that PIN. What it is about has the
// focus first, so that it is read before anything is typed. Escape and closing answer nothing.
(async function () {
  const $ = (id) => document.getElementById(id);
  const shown = await window.puckWindow.confirm();
  if (!shown) return window.puckWindow.close();
  const { mode, step, current } = shown;
  const fresh = $("fresh"), again = $("again"), pin = $("pin"), problem = $("problem"), go = $("go");
  let busy = false;
  let right = false;

  const title = mode === "step" ? (step.kind === "destroy" ? "confirm.delete" : "confirm.buy") : mode === "tresor" ? "confirm.useVault" : mode === "pin" ? (current ? "confirm.replace" : "confirm.set") : "confirm.remove";
  $("title").textContent = document.title = t(title);
  const line = (text, name) => {
    if (!text) return;
    const p = document.createElement("p");
    p.textContent = text;
    if (name) p.className = name;
    $("about").append(p);
  };
  const fill = (key, x) => t(key, { x });
  if (mode === "step") {
    line(step.summary, "lines");
    line(step.command, "exact");
    if (step.cut) line(t("confirm.cut"));
    if (step.folder) line(fill("confirm.folder", step.folder));
    if (step.kind !== "destroy") line(step.amount ? fill("confirm.amount", step.amount) : t("confirm.noAmount"));
    if (step.place) line(fill("confirm.place", step.place));
    if (step.purpose) line(fill("confirm.purpose", step.purpose), "muted");
    line(t("confirm.once"), "muted");
  } else if (mode === "remove") line(shown.name || (shown.vault ? t("confirm.vault") : "PIN"));
  else if (mode === "tresor") line(t("confirm.useVault.what"));
  else line(t("confirm.what"));

  $("new").hidden = mode !== "pin";
  $("now").hidden = !current;
  $("fresh-label").textContent = t(current ? "confirm.newPin" : "confirm.pin");
  $("pin-label").textContent = t(mode === "pin" ? "confirm.oldPin" : shown.vault ? "confirm.vaultPin" : "confirm.pin");
  go.textContent = t(mode === "pin" ? "confirm.save" : mode === "remove" ? "confirm.removeIt" : "confirm.go");
  const lock = () => {
    $("other").hidden = !shown.otherKey || right;
    $("form").hidden = shown.otherKey && !right;
  };
  lock();
  $("right").addEventListener("click", () => {
    right = true;
    lock();
    (mode === "pin" ? fresh : pin).focus();
  });

  function say(key, left) {
    // emptied first, so that the same sentence is read out again
    problem.textContent = "";
    if (key) setTimeout(() => { problem.textContent = fill(`confirm.error.${key}`, String(left ?? "")); }, 60);
  }
  $("form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (busy) return;
    say("");
    if (mode === "pin" && fresh.value !== again.value) {
      say("differ");
      return fresh.focus();
    }
    const empty = mode === "pin" && !fresh.value ? fresh : current && !pin.value ? pin : undefined;
    if (empty) {
      say("empty");
      return empty.focus();
    }
    busy = true;
    go.setAttribute("aria-disabled", "true");
    let result;
    try {
      result = await window.puckWindow.confirmSend(pin.value, fresh.value, right);
    } catch {
      result = { error: "unreachable" };
    }
    if (result.ok) return;
    busy = false;
    go.removeAttribute("aria-disabled");
    if (!result.error) return;
    const known = ["wrong_pin", "pin_locked", "weak_pin", "too_late", "changed", "unreachable", "unreadable"];
    const vault = shown.vault && (result.error === "pin_locked" ? "vault_locked" : /^(code_needed|web_off|tresor_)/.test(result.error) && "vault");
    say(vault || (known.includes(result.error) ? result.error : "other"), result.left);
    if (result.error === "weak_pin") {
      fresh.value = again.value = "";
      fresh.focus();
    } else if (result.error === "wrong_pin") {
      pin.value = "";
      pin.focus();
    }
  });
  $("leave").addEventListener("click", () => void window.puckWindow.close());
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") void window.puckWindow.close();
  });
  $("about").focus();
})();
