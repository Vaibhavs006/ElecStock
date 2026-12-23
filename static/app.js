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
  // list or cabinet; the choice is remembered in this browser
  $$("[data-views]").forEach(box => {
    const key = box.dataset.views, buttons = $$("[data-view]", box);
    const show = v => { buttons.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.view === v))); $$("[data-panel]", box).forEach(p => { p.hidden = p.dataset.panel !== v; }); };
    buttons.forEach(b => b.addEventListener("click", () => { show(b.dataset.view); try { localStorage.setItem(key, b.dataset.view); } catch { /* private window */ } }));
    try { if (localStorage.getItem(key) === "cabinet") show("cabinet"); } catch { /* private window */ }
  });

  // ---- lists you can search and filter
  $$("[data-list]").forEach(box => {
    const text = $("[data-search]", box), chips = $$("[data-chip]", box), rows = $$("[data-tags]", box), none = $("[data-none]", box);
    let tag = "";
    const show = () => {
      const q = (text?.value || "").trim().toLowerCase();
      let n = 0;
      rows.forEach(r => {
        const on = (!tag || r.dataset.tags.split("|").includes(tag)) && r.textContent.toLowerCase().includes(q);
        r.hidden = !on; n += on;
      });
      if (none) none.hidden = n > 0;
    };
    const pick = value => { tag = value; chips.forEach(c => c.setAttribute("aria-pressed", String(c.dataset.chip === tag))); show(); };
    text?.addEventListener("input", show);
    chips.forEach(c => c.addEventListener("click", () => pick(c.dataset.chip)));
    const start = new URLSearchParams(location.search).get("show");
    if (start && chips.some(c => c.dataset.chip === start)) pick(start);
  });

  // ---- take out / put in: show what is there, warn before asking for too much
  $$("form[data-stock]").forEach(form => {
    const stock = data(form.dataset.stock), out = $("[data-avail]", form);
    const val = n => (form.querySelector(`[name=${n}]:checked`) || form.elements[n])?.value;
    const update = () => {
      const from = form.dataset.from, place = form.elements[from], type = val("type") || "OUT";
      const have = stock[val("component_id")]?.[place.value] || 0, qty = Number(val("qty")) || 0;
      const where = place.selectedOptions[0].text, short = type === "OUT" && qty > have;
      out.classList.toggle("bad", short);
      out.textContent = short ? `Only ${have.toLocaleString()} at ${where}. This would be rejected.`
        : qty ? (type === "OUT" ? `${where} will have ${(have - qty).toLocaleString()} left after this.`
          : `${where} will have ${(have + qty).toLocaleString()} after this.`)
        : `${have.toLocaleString()} available at ${where}.`;
    };
    form.addEventListener("input", update); update();
  });

