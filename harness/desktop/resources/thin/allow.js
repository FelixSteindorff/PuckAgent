// A step on this computer that waits for a yes. The words come from the helper (nanomuse/helper/words.py)
// and are shown as text. *Do not allow* has the focus; Enter and Escape both mean no.
(async function () {
  const $ = (id) => document.getElementById(id);
  const asked = await window.puckWindow.question();
  if (!asked) return window.puckWindow.close();
  for (const part of ["title", "text", "note", "scope"]) {
    $(part).textContent = asked[part];
    $(part).hidden = !asked[part];
  }
  document.title = asked.title;
  $("deny").addEventListener("click", () => void window.puckWindow.allow(asked.id, false));
  $("allow").addEventListener("click", () => void window.puckWindow.allow(asked.id, true));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") void window.puckWindow.allow(asked.id, false);
  });
  $("deny").focus();
})();
