(function () {
  const $ = (id) => document.getElementById(id);
  const input = $("address"), problem = $("problem"), status = $("status"), anyway = $("anyway"), connect = $("connect"), back = $("back");
  const params = new URLSearchParams(location.search);
  let busy = false;

  // the address in use, to correct it; and a way back when a server is set already
  const now = params.get("origin");
  if (now) {
    input.value = now;
    back.hidden = false;
  }
  input.focus();
  input.select();

  function say(key) {
    // emptied first, so that the same sentence is read out again
    problem.textContent = "";
    if (key) setTimeout(() => { problem.textContent = t(key); }, 60);
  }

  async function go(confirmed) {
    if (busy) return;
    busy = true;
    connect.setAttribute("aria-disabled", "true");
    input.removeAttribute("aria-invalid");
    say("");
    status.textContent = t("address.checking");
    let result;
    try {
      result = await window.puckWindow.connect(input.value, confirmed);
    } catch {
      result = { error: "unreachable" };
    }
    if (result.ok) {
      status.textContent = t(result.again ? "address.again" : "address.found");
      return;
    }
    busy = false;
    connect.removeAttribute("aria-disabled");
    status.textContent = "";
    anyway.hidden = result.error !== "confirm";
    say(`error.${result.error}`);
    if (result.error === "confirm") anyway.focus();
    else {
      input.setAttribute("aria-invalid", "true");
      input.focus();
    }
  }

  // another address needs its own yes
  input.addEventListener("input", () => { anyway.hidden = true; });
  $("form").addEventListener("submit", (event) => { event.preventDefault(); void go(false); });
  anyway.addEventListener("click", () => void go(true));
  back.addEventListener("click", () => void window.puckWindow.back());
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !back.hidden) void window.puckWindow.back();
  });
})();
