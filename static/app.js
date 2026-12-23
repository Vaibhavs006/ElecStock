// Page behaviour. Kept in this file (no inline scripts) so the Content-Security-Policy can forbid them.
(() => {
  const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const data = id => { const el = document.getElementById(id); return el && JSON.parse(el.textContent); };

  $$("[data-autosubmit]").forEach(el => el.addEventListener("change", () => el.form.submit()));
  $$("[data-print]").forEach(el => el.addEventListener("click", () => window.print()));
  // a form that came back with errors, or an edit link, opens its dialog straight away
  $$(".modal[data-open]").forEach(el => bootstrap.Modal.getOrCreateInstance(el).show());
  $$(".modal").forEach(el => {
    el.addEventListener("shown.bs.modal", () => ($(".is-invalid", el) || $("input:not([type=hidden]), select", el))?.focus());
    if (el.dataset.back) el.addEventListener("hidden.bs.modal", () => { location.href = el.dataset.back; });
  });
  // one click only: the button is locked while the page is being saved
  $$("form[method=post]").forEach(f => f.addEventListener("submit", () =>
    setTimeout(() => $$("button:not([type=button])", f).forEach(b => { b.disabled = true; }))));
  window.addEventListener("pageshow", e => { if (e.persisted) location.reload(); });

  // "/" jumps to the search box
  document.addEventListener("keydown", e => {
    if (e.key === "/" && !e.metaKey && !e.ctrlKey && !e.target.closest("input, select, textarea")) { e.preventDefault(); $(".find input")?.focus(); }
  });
