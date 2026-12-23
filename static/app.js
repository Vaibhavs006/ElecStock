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

  // the "SQL" button takes you to the panel, and steps aside while the panel is on screen
  const jump = $(".sqljump"), panel = $("#sql");
  if (jump && panel) new IntersectionObserver(([e]) => jump.classList.toggle("away", e.isIntersecting)).observe(panel);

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

  // ---- several parts in one form, with a stock note under each
  const basket = $("form[data-basket]");
  let addPart = null;
  if (basket) {
    const stock = data(basket.dataset.basket), box = $("[data-lines]", basket), tpl = $("#line-template"), place = basket.elements.location_id;
    const refresh = () => {
      const out = $("[name=type]:checked", basket).value === "OUT", where = place.selectedOptions[0].text, wanted = {};
      $$("[data-line]", box).forEach(line => {
        const id = $("select", line).value, qty = Number($("input", line).value) || 0, note = $("[data-avail]", line);
        const have = (stock[id]?.[place.value] || 0) - (out ? wanted[id] || 0 : 0);
        wanted[id] = (wanted[id] || 0) + qty;
        const short = Boolean(id) && out && qty > have;
        note.classList.toggle("bad", short);
        note.textContent = !id ? "" : short ? `${have > 0 ? "Only " + have.toLocaleString() : "None"} at ${where}. This would be rejected.`
          : qty ? `${(out ? have - qty : have + qty).toLocaleString()} at ${where} after this` : `${have.toLocaleString()} at ${where}`;
      });
    };
    const addLine = () => { box.append(tpl.content.cloneNode(true)); return box.lastElementChild; };
    // used by the scanner: a part already on the list is not added twice
    addPart = id => {
      const lines = $$("[data-line]", box);
      if (!$(`option[value="${id}"]`, tpl.content)) return null;
      let line = lines.find(l => $("select", l).value === id), isNew = !line;
      if (!line) line = lines.find(l => !$("select", l).value) || addLine();
      $("select", line).value = id; refresh();
      return { name: $("select", line).selectedOptions[0].text, isNew, line };
    };
    $("[data-add]", basket).addEventListener("click", () => { $("select", addLine()).focus(); refresh(); });
    box.addEventListener("click", e => { const b = e.target.closest("[data-remove]"); if (b) { b.closest("[data-line]").remove(); refresh(); } });
    basket.addEventListener("input", refresh); refresh();
    // tapping a drawer adds that part and puts the cursor on its quantity; picked drawers stay marked
    const mark = () => { const on = $$("[data-line] select", box).map(s => s.value); $$("[data-pick]").forEach(d => d.classList.toggle("on", on.includes(d.dataset.pick))); };
    $$("[data-pick]").forEach(d => d.addEventListener("click", () => { const hit = addPart(d.dataset.pick); if (hit) { mark(); $("input", hit.line).focus(); } }));
    basket.addEventListener("input", mark); box.addEventListener("click", () => setTimeout(mark)); mark();
  }

  // ---- QR scanner: live camera where the browser allows it (https or this computer), otherwise a photo
  const scan = $("#scan");
  if (scan && addPart) {
    const video = $("video", scan), cam = $("[data-cam]", scan), text = $("[data-scan-text]", scan), file = $("[data-scan-file]", scan);
    let stream = null, timer = null, last = "", target = null;
    const reader = () => window.jsQR ? Promise.resolve() : new Promise((ok, no) => {
      const s = document.createElement("script"); s.src = "https://cdn.jsdelivr.net/npm/jsqr@1.4.0/dist/jsQR.js"; s.onload = ok; s.onerror = no; document.head.append(s);
    });
    const read = (source, w, h) => {
      const k = Math.min(1, 1000 / Math.max(w, h)), c = document.createElement("canvas"); c.width = Math.round(w * k); c.height = Math.round(h * k);
      const g = c.getContext("2d", { willReadFrequently: true }); g.drawImage(source, 0, 0, c.width, c.height);
      return window.jsQR(g.getImageData(0, 0, c.width, c.height).data, c.width, c.height)?.data;
    };
    const found = code => {
      let id = null;
      try { const u = new URL(code); if (u.pathname.endsWith("/movements")) id = u.searchParams.get("component_id"); } catch { /* not a link */ }
      const hit = id && /^\d+$/.test(id) && addPart(id);
      if (hit) target = hit.line;
      text.textContent = hit ? `${hit.isNew ? "Added" : "Already on your list:"} ${hit.name}. Scan another, or press Done.` : "That isn't an ElecStock label.";
    };
    const stop = () => { clearTimeout(timer); stream?.getTracks().forEach(t => t.stop()); stream = null; cam.hidden = true; };
    const loop = () => {
      if (!stream) return;
      const code = video.videoWidth && read(video, video.videoWidth, video.videoHeight);
      if (code && code !== last) { last = code; found(code); }
      timer = setTimeout(loop, 200);
    };
    scan.addEventListener("shown.bs.modal", async () => {
      last = ""; target = null;
      try { await reader(); } catch { text.textContent = "The scanner needs an internet connection the first time. Choose the part from the list instead."; return; }
      if (!navigator.mediaDevices?.getUserMedia) { text.textContent = "Live scanning needs a secure (https) address. Take a photo of the code instead."; return; }
      text.textContent = "Starting the camera…";
      try {
        const s = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
        if (!scan.classList.contains("show")) { s.getTracks().forEach(t => t.stop()); return; }  // closed while waiting
        stream = s; video.srcObject = s; await video.play();
        cam.hidden = false; text.textContent = "Point the camera at a label."; loop();
      } catch { stop(); text.textContent = "The camera isn't available. Take a photo of the code instead."; }
    });
    scan.addEventListener("hidden.bs.modal", () => { stop(); if (target) $("input", target).focus(); });
    file.addEventListener("change", async () => {
      if (!file.files[0]) return;
      text.textContent = "Reading the photo…";
      try {
        await reader(); const img = await createImageBitmap(file.files[0]); const code = read(img, img.width, img.height);
        code ? found(code) : text.textContent = "No code found in that photo. Get closer and try again.";
      } catch { text.textContent = "That photo couldn't be read. Try again."; }
      file.value = "";
    });
  }

  // ---- charts
  if (window.Chart) {
    const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
    Object.assign(Chart.defaults, { color: css("--muted"), maintainAspectRatio: false, animation: false });
    Chart.defaults.font.family = css("--bs-body-font-family"); Chart.defaults.font.size = 13;
    const scales = { x: { grid: { display: false }, border: { color: css("--line") } },
      y: { beginAtZero: true, grid: { color: "#edf1ef" }, border: { display: false }, ticks: { maxTicksLimit: 6 } } };
    const u = data("usage-data");
    if (u) new Chart($("#usage"), { type: "bar",
      data: { labels: u.labels, datasets: [{ label: "Taken out", data: u.values, backgroundColor: css("--green"), borderRadius: { topLeft: 4, topRight: 4 }, maxBarThickness: 30 }] },
      options: { plugins: { legend: { display: false } }, scales } });
    const f = data("forecast-data");
    if (f) {
      const line = (label, values, color, dash) => ({ label, data: values, borderColor: color, backgroundColor: color, borderWidth: 2, borderDash: dash, pointRadius: 0, pointHoverRadius: 5, pointHitRadius: 14 });
      new Chart($("#fc"), { type: "line",
        data: { labels: f.labels, datasets: [
          { ...line("Actual use", f.actual, css("--ink")), pointRadius: f.spikes.map(s => s ? 6 : 3), pointBackgroundColor: f.spikes.map(s => s ? css("--copper") : css("--ink")) },
          line("Moving average", f.ma, css("--blue"), [7, 4]), line("Smoothing", f.es, css("--green"), [2, 3])] },
        options: { interaction: { mode: "index", intersect: false }, scales,
          plugins: { legend: { position: "bottom", labels: { usePointStyle: true, pointStyle: "line", boxWidth: 30 } },
            tooltip: { callbacks: { footer: i => f.spikes[i[0].dataIndex] ? "Deadline month" : "" } } } } });
    }
  }
})();
